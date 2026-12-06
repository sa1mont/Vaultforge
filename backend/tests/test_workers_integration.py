import asyncio
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.modules.events.models import OutboxEvent
from app.db.session import SessionLocal, engine
from app.modules.catalog.models import ItemTemplate
from app.modules.catalog.schemas import ItemTemplateCreate
from app.modules.catalog.service import create_template
from app.modules.crafting import service
from app.modules.crafting.models import CraftingCommand, CraftingJob, Recipe, RecipeInput, RecipeOutput
from app.modules.crafting.schemas import JobSettle, JobStart, RecipeCreate, RecipeMaterial
from app.modules.inventory.models import Inventory, InventoryStack
from app.modules.inventory.schemas import WarehouseCreate
from app.modules.inventory.service import add_items, create_warehouse, get_inventory, remove_items
from app.modules.players.models import Player
from app.modules.players.service import create_player
from app.workers.dispatch import claim_due_jobs, process_claim, record_failure
from app.workers.domain import completion_key


def require_test_database():
    if not get_settings().postgres_db.endswith("_test"):
        pytest.skip("Use a dedicated migrated database ending in _test")


async def setup_job(session, suffix, *, full_output=False):
    player = await create_player(session, f"worker_{suffix}")
    ore = await create_template(session, ItemTemplateCreate(
        code=f"ore_{suffix}", name="Ore", rarity="common", max_stack=100,
    ))
    ingot = await create_template(session, ItemTemplateCreate(
        code=f"ingot_{suffix}", name="Ingot", rarity="common", max_stack=100,
    ))
    await add_items(session, player.inventory.id, ore.id, 10)
    output = player.inventory.id
    if full_output:
        warehouse = await create_warehouse(session, WarehouseCreate(player_id=player.id, capacity=1))
        output = warehouse.id
        await add_items(session, output, ore.id, 1)
    recipe = await service.create_recipe(session, RecipeCreate(
        code=f"worker_recipe_{suffix}", name="Worker recipe", duration_seconds=1,
        inputs=[RecipeMaterial(item_template_id=ore.id, quantity=3)],
        outputs=[RecipeMaterial(item_template_id=ingot.id, quantity=1)],
    ))
    body = JobStart(recipe_id=recipe.id, source_inventory_id=player.inventory.id,
                    output_inventory_id=output, idempotency_key=uuid4())
    started = await service.start_job(session, body)
    return player, ore, ingot, output, body, started.job


async def make_due(session, job_id):
    # Integration-only helper: use coherent timestamps, not sleep or production edits.
    async with session.begin():
        row = await session.get(CraftingJob, job_id, with_for_update=True)
        now = (await session.execute(select(func.clock_timestamp()))).scalar_one()
        row.started_at = now - timedelta(seconds=10)
        row.ready_at = row.started_at + timedelta(seconds=row.duration_seconds)
        row.next_attempt_at = row.ready_at
        await session.flush()


async def total_item(session, inventory_id, item_id):
    inventory = await get_inventory(session, inventory_id)
    return sum(slot.quantity for slot in inventory.slots if slot.item_template_id == item_id)


async def only_claim(session, job_id, lease_seconds=120):
    # Scope claims to synthetic rows only, even if the test DB has older data.
    claims = await claim_due_jobs(session, limit=100, lease_seconds=lease_seconds, job_ids=(job_id,))
    matches = [claim for claim in claims if claim.job_id == job_id]
    assert len(matches) == 1
    return matches[0]


@pytest.mark.integration
@pytest.mark.asyncio
async def test_expired_lease_reclaims_and_fences_old_delivery():
    require_test_database()
    suffix = uuid4().hex[:12]
    try:
        async with engine.connect() as connection:
            outer = await connection.begin()
            try:
                async with AsyncSession(bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint") as session:
                    player, ore, ingot, output, body, job = await setup_job(session, suffix)
                    await make_due(session, job.id)
                    first = await only_claim(session, job.id, lease_seconds=120)
                    assert first.attempt == 1
                    assert not any(c.job_id == job.id for c in await claim_due_jobs(session, limit=100, lease_seconds=120, job_ids=(job.id,)))
                    # Simulate a lost broker message by expiring the DB lease.
                    async with session.begin():
                        row = await session.get(CraftingJob, job.id, with_for_update=True)
                        row.next_attempt_at = row.ready_at
                        await session.flush()
                    second = await only_claim(session, job.id)
                    assert second.attempt == 2 and first.token != second.token
                    assert await process_claim(session, job.id, first.token) == "ignored"
                    assert not await record_failure(session, job.id, first.token, "stale_error")
                    assert await process_claim(session, job.id, second.token) == "completed"
                    assert await process_claim(session, job.id, second.token) == "replayed"
                    assert await total_item(session, output, ingot.id) == 1
                    assert await total_item(session, player.inventory.id, ore.id) == 7
                    current = await service.get_job(session, job.id)
                    assert current.status == "completed" and current.next_attempt_at is None
                    assert current.auto_attempts == 2 and current.last_auto_error is None
                    assert (await session.get(CraftingJob, job.id)).dispatch_token is None
            finally:
                if outer.is_active:
                    await outer.rollback()
    finally:
        await engine.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_full_destination_retries_with_backoff_and_recovers():
    require_test_database()
    suffix = uuid4().hex[:12]
    try:
        async with engine.connect() as connection:
            outer = await connection.begin()
            try:
                async with AsyncSession(bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint") as session:
                    _, ore, ingot, output, _, job = await setup_job(session, suffix, full_output=True)
                    await make_due(session, job.id)
                    claim = await only_claim(session, job.id)
                    assert await process_claim(session, job.id, claim.token) == "deferred:inventory_full"
                    current = await service.get_job(session, job.id)
                    assert current.status == "pending" and current.last_auto_error == "inventory_full"
                    assert current.next_attempt_at > current.ready_at
                    assert await total_item(session, output, ingot.id) == 0
                    assert await session.get(CraftingCommand, completion_key(job.id)) is None
                    queue = await service.get_queue_state(session)
                    assert queue.retry_waiting >= 1
                    await session.rollback()
                    assert not any(c.job_id == job.id for c in await claim_due_jobs(session, limit=100, lease_seconds=120, job_ids=(job.id,)))
                    await remove_items(session, output, 0, 1)
                    async with session.begin():
                        row = await session.get(CraftingJob, job.id, with_for_update=True)
                        row.next_attempt_at = row.ready_at
                        await session.flush()
                    retry = await only_claim(session, job.id)
                    assert retry.attempt == 2
                    assert await process_claim(session, job.id, retry.token) == "completed"
                    assert await total_item(session, output, ingot.id) == 1
                    assert (await service.get_job(session, job.id)).last_auto_error is None
            finally:
                if outer.is_active:
                    await outer.rollback()
    finally:
        await engine.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_two_scanners_claim_once_and_manual_cancel_fences_worker():
    require_test_database()
    suffix = uuid4().hex[:12]
    keys = []
    try:
        async with SessionLocal() as session:
            player, ore, ingot, output, body, job = await setup_job(session, suffix)
            keys.extend([body.idempotency_key, completion_key(job.id)])
            await make_due(session, job.id)

        async def scan():
            async with SessionLocal() as session:
                return await claim_due_jobs(session, limit=100, lease_seconds=120, job_ids=(job.id,))

        scans = await asyncio.wait_for(asyncio.gather(scan(), scan()), timeout=20)
        claims = [claim for batch in scans for claim in batch if claim.job_id == job.id]
        assert len(claims) == 1
        cancel = JobSettle(idempotency_key=uuid4())
        keys.append(cancel.idempotency_key)
        async with SessionLocal() as session:
            cancelled = await service.cancel_job(session, job.id, cancel)
            assert cancelled.job.status == "cancelled"
            assert await process_claim(session, job.id, claims[0].token) == "ignored"
            assert await total_item(session, output, ore.id) == 10
            assert await total_item(session, output, ingot.id) == 0
            assert (await session.get(CraftingJob, job.id)).dispatch_token is None
    finally:
        try:
            async with SessionLocal.begin() as session:
                players = select(Player.id).where(Player.username == f"worker_{suffix}")
                for event_player_id in (await session.scalars(players)).all():
                    await session.execute(delete(OutboxEvent).where(OutboxEvent.player_ids.contains([str(event_player_id)])))
                inventories = select(Inventory.id).where(Inventory.player_id.in_(players))
                recipes = select(Recipe.id).where(Recipe.code == f"worker_recipe_{suffix}")
                await session.execute(delete(CraftingCommand).where(CraftingCommand.idempotency_key.in_(keys)))
                await session.execute(delete(CraftingJob).where(CraftingJob.player_id.in_(players)))
                await session.execute(delete(RecipeInput).where(RecipeInput.recipe_id.in_(recipes)))
                await session.execute(delete(RecipeOutput).where(RecipeOutput.recipe_id.in_(recipes)))
                await session.execute(delete(Recipe).where(Recipe.code == f"worker_recipe_{suffix}"))
                await session.execute(delete(InventoryStack).where(InventoryStack.inventory_id.in_(inventories)))
                await session.execute(delete(Inventory).where(Inventory.player_id.in_(players)))
                await session.execute(delete(Player).where(Player.username == f"worker_{suffix}"))
                await session.execute(delete(ItemTemplate).where(ItemTemplate.code.in_([f"ore_{suffix}", f"ingot_{suffix}"])))
        finally:
            await engine.dispose()
