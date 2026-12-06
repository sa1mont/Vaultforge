import asyncio
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.session import SessionLocal, engine
from app.modules.catalog.schemas import ItemTemplateCreate
from app.modules.catalog.service import create_template
from app.modules.events.domain import CHANNEL, EventEnvelope
from app.modules.events.models import OutboxEvent
from app.modules.events.relay import claim_events, deliver_claim, finish_claim
from app.modules.events.service import emit_event, list_events
from app.modules.inventory.service import add_items, add_items_in_transaction, get_inventory, lock_inventories
from app.modules.players.service import create_player


def require_test_database():
    if not get_settings().postgres_db.endswith("_test"):
        pytest.skip("Use a dedicated migrated database ending in _test")


@pytest.mark.integration
@pytest.mark.asyncio
async def test_event_is_atomic_with_inventory_and_rollback():
    require_test_database()
    try:
        async with engine.connect() as connection:
            outer = await connection.begin()
            try:
                async with AsyncSession(bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint") as session:
                    suffix = uuid4().hex[:12]
                    player = await create_player(session, f"event_{suffix}")
                    template = await create_template(session, ItemTemplateCreate(
                        code=f"event_{suffix}", name="Ore", rarity="common", max_stack=100,
                    ))
                    bag = player.inventory.id
                    await add_items(session, bag, template.id, 5)
                    events = await list_events(session, player_id=player.id, event_type="inventory.changed", limit=20, offset=0)
                    assert len(events) == 1 and events[0].payload["quantity"] == 5
                    assert events[0].published_at is None
                    await session.rollback()

                    with pytest.raises(RuntimeError, match="forced rollback"):
                        async with session.begin():
                            inventory = (await lock_inventories(session, bag))[bag]
                            await add_items_in_transaction(session, inventory, template.id, 2)
                            await session.flush()  # even a flushed event must roll back
                            raise RuntimeError("forced rollback")

                    current = await get_inventory(session, bag)
                    assert sum(s.quantity for s in current.slots) == 5
                    events = await list_events(session, player_id=player.id, event_type="inventory.changed", limit=20, offset=0)
                    assert len(events) == 1 and events[0].payload["quantity"] == 5
                    created = await list_events(session, player_id=player.id, event_type="player.created", limit=20, offset=0)
                    assert len(created) == 1
            finally:
                if outer.is_active:
                    await outer.rollback()
    finally:
        await engine.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_relay_retries_and_preserves_id_on_lost_ack():
    require_test_database()
    try:
        async with engine.connect() as connection:
            outer = await connection.begin()
            try:
                async with AsyncSession(bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint") as session:
                    async with session.begin():
                        event_id = emit_event(session, "inventory.changed", "inventory", uuid4(), [uuid4()], {"quantity": 5})
                    first, = await claim_events(session, limit=10, lease_seconds=120, event_ids=(event_id,))
                    assert first.attempt == 1

                    async def fail(channel, body):
                        raise OSError("fake Redis failure")

                    assert await deliver_claim(session, first, fail) == "deferred"
                    row = await session.get(OutboxEvent, event_id)
                    assert row.published_at is None and row.last_error == "redis_publish_failed"
                    assert row.lease_token is None
                    await session.rollback()
                    assert not await claim_events(session, limit=10, lease_seconds=120, event_ids=(event_id,))

                    async def expire():
                        async with session.begin():
                            row = await session.get(OutboxEvent, event_id, with_for_update=True)
                            now = (await session.execute(select(func.clock_timestamp()))).scalar_one()
                            row.next_attempt_at = now
                            await session.flush()

                    await expire()
                    second, = await claim_events(session, limit=10, lease_seconds=120, event_ids=(event_id,))
                    seen = []

                    async def publish(channel, body):
                        assert channel == CHANNEL
                        seen.append(EventEnvelope.model_validate_json(body))
                        return 0  # publishing with no live subscribers is still success

                    # Simulate a crash after publish but before recording success.
                    await publish(CHANNEL, second.event.model_dump_json())
                    await expire()
                    third, = await claim_events(session, limit=10, lease_seconds=120, event_ids=(event_id,))
                    assert second.token != third.token and third.attempt == 3
                    assert not await finish_claim(session, second)
                    assert await deliver_claim(session, third, publish) == "published"
                    assert len(seen) == 2 and seen[0] == seen[1] and seen[0].id == event_id
                    row = await session.get(OutboxEvent, event_id)
                    assert row.published_at is not None and row.next_attempt_at is None and row.lease_token is None
                    assert row.attempt_count == 3
                    await session.rollback()
                    assert not await claim_events(session, limit=10, lease_seconds=120, event_ids=(event_id,))
            finally:
                if outer.is_active:
                    await outer.rollback()
    finally:
        await engine.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_two_relays_claim_one_event_once():
    require_test_database()
    event_id = None
    try:
        async with SessionLocal.begin() as session:
            event_id = emit_event(session, "player.created", "player", uuid4(), [uuid4()], {})

        async def scan():
            async with SessionLocal() as session:
                return await claim_events(session, limit=10, lease_seconds=120, event_ids=(event_id,))

        batches = await asyncio.wait_for(asyncio.gather(scan(), scan()), timeout=20)
        claims = [claim for batch in batches for claim in batch]
        assert len(claims) == 1 and claims[0].event.id == event_id
    finally:
        try:
            if event_id is not None:
                async with SessionLocal.begin() as session:
                    await session.execute(delete(OutboxEvent).where(OutboxEvent.id == event_id))
        finally:
            await engine.dispose()
