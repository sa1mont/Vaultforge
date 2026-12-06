from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.modules.events.models import OutboxEvent
from app.db.session import engine
from app.modules.inventory.models import Inventory
from app.modules.players.service import UsernameTaken, create_player, get_player, list_players


@pytest.mark.integration
@pytest.mark.asyncio
async def test_create_player_is_atomic_and_duplicate_is_rejected():
    # Never run this write test against the normal development database.
    if not get_settings().postgres_db.endswith("_test"):
        pytest.skip("Use a dedicated migrated database ending in _test")

    username = f"test_{uuid4().hex[:20]}"
    try:
        async with engine.connect() as connection:
            outer = await connection.begin()
            try:
                # Service commits are savepoints, not commits of the outer test transaction.
                async with AsyncSession(
                    bind=connection,
                    expire_on_commit=False,
                    join_transaction_mode="create_savepoint",
                ) as session:
                    profile = await create_player(session, username)
                    assert profile.username == username
                    assert profile.inventory.kind == "bag"
                    assert profile.inventory.capacity == 20

                    with pytest.raises(UsernameTaken):
                        await create_player(session, username)

                    loaded = await get_player(session, profile.id)
                    assert loaded == profile
                    # Paginated list used by the player selector; keep the test isolated.
                    offset = 0
                    found = []
                    while True:
                        profiles = await list_players(session, limit=500, offset=offset)
                        found.extend(p for p in profiles if p.id == profile.id)
                        if len(profiles) < 500:
                            break
                        offset += 500
                    assert found == [profile]
                    rows = await session.execute(
                        select(Inventory).where(Inventory.player_id == profile.id)
                    )
                    assert len(rows.scalars().all()) == 1
            finally:
                if outer.is_active:
                    await outer.rollback()
    finally:
        await engine.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_concurrent_registration_only_one_wins():
    import asyncio

    from sqlalchemy import delete

    from app.db.session import SessionLocal
    from app.modules.players.models import Player

    if not get_settings().postgres_db.endswith("_test"):
        pytest.skip("Use a dedicated migrated database ending in _test")

    username = f"test_race_{uuid4().hex[:16]}"

    async def contender():
        async with SessionLocal() as session:
            try:
                return await create_player(session, username)
            except UsernameTaken:
                return None

    try:
        results = await asyncio.gather(contender(), contender())
        assert sum(result is not None for result in results) == 1

        async with SessionLocal() as session:
            player_ids = await session.scalars(
                select(Player.id).where(Player.username == username)
            )
            ids = list(player_ids)
            assert len(ids) == 1

            inventories = await session.scalars(
                select(Inventory).where(Inventory.player_id == ids[0])
            )
            assert len(list(inventories)) == 1
    finally:
        try:
            # Delete only the unique synthetic records created by this test.
            async with SessionLocal.begin() as session:
                player_ids = select(Player.id).where(Player.username == username)
                for event_player_id in (await session.scalars(player_ids)).all():
                    await session.execute(delete(OutboxEvent).where(OutboxEvent.player_ids.contains([str(event_player_id)])))
                await session.execute(
                    delete(Inventory).where(Inventory.player_id.in_(player_ids))
                )
                await session.execute(
                    delete(Player).where(Player.username == username)
                )
        finally:
            await engine.dispose()
