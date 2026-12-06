import asyncio
from uuid import uuid4

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.modules.events.models import OutboxEvent
from app.db.session import SessionLocal, engine
from app.modules.catalog.models import ItemTemplate
from app.modules.catalog.schemas import ItemTemplateCreate
from app.modules.catalog.service import create_template
from app.modules.crafting import service
from app.modules.crafting.domain import CraftingError
from app.modules.crafting.models import Recipe, RecipeInput, RecipeOutput, CraftingCommand, CraftingJob
from app.modules.crafting.schemas import RecipeCreate, RecipeMaterial, JobStart, JobSettle
from app.modules.inventory.domain import InventoryError
from app.modules.inventory.models import Inventory, InventoryStack
from app.modules.inventory.schemas import WarehouseCreate
from app.modules.inventory.service import add_items, get_inventory, create_warehouse
from app.modules.players.models import Player
from app.modules.players.service import create_player


def require_test_database():
    if not get_settings().postgres_db.endswith("_test"):
        pytest.skip("Use a dedicated migrated database ending in _test")


async def prepare(session, suffix, duration):
    player = await create_player(session, f"craft_{suffix}")
    # Ore spans multiple slots; output includes a second item for rollback checks.
    templates = []
    for name, maximum in (("ore", 4), ("coal", 20), ("ingot", 20), ("slag", 20)):
        templates.append(await create_template(session, ItemTemplateCreate(
            code=f"{name}_{suffix}", name=name, rarity="common", max_stack=maximum,
        )))
    ore, coal, ingot, slag = templates
    recipe = await service.create_recipe(session, RecipeCreate(
        code=f"smelt_{suffix}", name="Smelting", duration_seconds=duration,
        inputs=[RecipeMaterial(item_template_id=ore.id, quantity=3), RecipeMaterial(item_template_id=coal.id, quantity=1)],
        outputs=[RecipeMaterial(item_template_id=ingot.id, quantity=1), RecipeMaterial(item_template_id=slag.id, quantity=1)],
    ))
    await add_items(session, player.inventory.id, ore.id, 10)
    await add_items(session, player.inventory.id, coal.id, 3)
    return player, recipe, templates


async def quantities(session, bag, templates):
    state = await get_inventory(session, bag)
    return [sum(slot.quantity for slot in state.slots if slot.item_template_id == item.id) for item in templates]


def start_body(recipe, player, batch=1, output=None):
    return JobStart(recipe_id=recipe.id, source_inventory_id=player.inventory.id,
                    output_inventory_id=output, batch_size=batch, idempotency_key=uuid4())


@pytest.mark.integration
@pytest.mark.asyncio
async def test_reservations_replay_cancel_and_no_materials():
    require_test_database()
    suffix = uuid4().hex[:12]
    try:
        async with engine.connect() as connection:
            outer = await connection.begin()
            try:
                async with AsyncSession(bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint") as session:
                    player, recipe, templates = await prepare(session, suffix, 300)
                    bag = player.inventory.id
                    body = start_body(recipe, player, 2)
                    created = await service.start_job(session, body)
                    again = await service.start_job(session, body)
                    assert not created.replayed and again.replayed and created.job == again.job
                    assert created.job.duration_seconds == 600
                    with pytest.raises(CraftingError) as caught:
                        await service.start_job(session, body.model_copy(update={"batch_size": 1}))
                    assert caught.value.code == "idempotency_conflict"

                    early = JobSettle(idempotency_key=uuid4())
                    with pytest.raises(CraftingError) as caught:
                        await service.complete_job(session, created.job.id, early)
                    assert caught.value.code == "job_not_ready"
                    failed = start_body(recipe, player, 2)
                    with pytest.raises(InventoryError) as caught:
                        await service.start_job(session, failed)
                    assert caught.value.code == "insufficient_materials"

                    assert await quantities(session, bag, templates) == [4, 1, 0, 0]
                    assert await session.get(CraftingCommand, failed.idempotency_key) is None
                    assert await session.get(CraftingCommand, early.idempotency_key) is None
                    await session.rollback()

                    cancel = JobSettle(idempotency_key=uuid4())
                    result = await service.cancel_job(session, created.job.id, cancel)
                    assert result.job.status == "cancelled"
                    assert result.job.settled_inventory_id == bag
                    assert (await service.cancel_job(session, created.job.id, cancel)).replayed
                    assert (await service.start_job(session, body)).job.status == "pending"
                    with pytest.raises(CraftingError) as caught:
                        await service.complete_job(session, created.job.id, JobSettle(idempotency_key=uuid4()))
                    assert caught.value.code == "job_inactive"
                    assert await quantities(session, bag, templates) == [10, 3, 0, 0]
                    assert (await service.get_job(session, created.job.id)).status == "cancelled"
                    event_types = (await session.scalars(select(OutboxEvent.event_type).where(
                        OutboxEvent.aggregate_id == created.job.id,
                    ))).all()
                    assert sorted(event_types) == ["crafting.cancelled", "crafting.started"]
            finally:
                if outer.is_active:
                    await outer.rollback()
    finally:
        await engine.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_ready_job_output_capacity_rollback_and_retry():
    require_test_database()
    suffix = uuid4().hex[:12]
    try:
        async with engine.connect() as connection:
            outer = await connection.begin()
            try:
                async with AsyncSession(bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint") as session:
                    player, recipe, templates = await prepare(session, suffix, 1)
                    warehouse = await create_warehouse(session, WarehouseCreate(player_id=player.id, capacity=1))
                    body = start_body(recipe, player, output=warehouse.id)
                    started = await service.start_job(session, body)
                    # Two different outputs cannot both fit in one empty slot.
                    await asyncio.sleep(1.1)
                    completion = JobSettle(idempotency_key=uuid4())
                    with pytest.raises(InventoryError) as caught:
                        await service.complete_job(session, started.job.id, completion)
                    assert caught.value.code == "inventory_full"
                    assert (await get_inventory(session, warehouse.id)).used_slots == 0
                    assert (await service.get_job(session, started.job.id)).status == "pending"
                    assert await session.get(CraftingCommand, completion.idempotency_key) is None
                    await session.rollback()

                    # Failed command left no key; redirect result to the same owner's bag.
                    completion = completion.model_copy(update={"inventory_id": player.inventory.id})
                    completed = await service.complete_job(session, started.job.id, completion)
                    assert completed.job.status == "completed"
                    assert completed.job.finished_at >= completed.job.ready_at
                    assert (await service.complete_job(session, started.job.id, completion)).replayed
                    assert await quantities(session, player.inventory.id, templates) == [7, 2, 1, 1]
                    assert (await get_inventory(session, warehouse.id)).used_slots == 0
            finally:
                if outer.is_active:
                    await outer.rollback()
    finally:
        await engine.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_concurrent_completion_vs_cancel_and_replay():
    require_test_database()
    suffix = uuid4().hex[:12]
    keys = []
    try:
        async with SessionLocal() as session:
            player, recipe, templates = await prepare(session, suffix, 1)
        starts = [start_body(recipe, player, 2), start_body(recipe, player, 2)]
        keys.extend(body.idempotency_key for body in starts)

        async def run_start(body):
            async with SessionLocal() as session:
                try:
                    return await service.start_job(session, body)
                except InventoryError as error:
                    return error.code

        start_results = await asyncio.wait_for(asyncio.gather(
            run_start(starts[0]), run_start(starts[1]), run_start(starts[0]),
        ), timeout=30)
        accepted = [r for r in start_results if not isinstance(r, str)]
        assert sum(not r.replayed for r in accepted) == 1
        assert all(r.job == accepted[0].job for r in accepted)
        assert all(r == "insufficient_materials" for r in start_results if isinstance(r, str))
        job_id = accepted[0].job.id
        if not isinstance(start_results[0], str):
            assert sorted(r.replayed for r in accepted) == [False, True]
        else:
            assert len(accepted) == 1
        async with SessionLocal() as session:
            assert await quantities(session, player.inventory.id, templates) == [4, 1, 0, 0]
        await asyncio.sleep(2.1)
        complete, cancel = JobSettle(idempotency_key=uuid4()), JobSettle(idempotency_key=uuid4())
        keys.extend((complete.idempotency_key, cancel.idempotency_key))

        async def run(action, body):
            async with SessionLocal() as session:
                try:
                    return await service.settle_job(session, job_id, body, action)
                except CraftingError as error:
                    return error.code

        results = await asyncio.wait_for(asyncio.gather(
            run("complete", complete), run("cancel", cancel), run("complete", complete),
        ), timeout=30)
        successes = [r for r in results if not isinstance(r, str)]
        assert sum(not r.replayed for r in successes) == 1
        assert all(r.job == successes[0].job for r in successes)
        assert all(r == "job_inactive" for r in results if isinstance(r, str))
        if successes[0].job.status == "completed":
            assert sorted(r.replayed for r in successes) == [False, True]
            expected = [4, 1, 2, 2]
        else:
            assert len(successes) == 1
            expected = [10, 3, 0, 0]

        async with SessionLocal() as session:
            assert await quantities(session, player.inventory.id, templates) == expected
            assert (await service.get_job(session, job_id)).status in ("completed", "cancelled")
    finally:
        try:
            async with SessionLocal.begin() as session:
                players = select(Player.id).where(Player.username == f"craft_{suffix}")
                for event_player_id in (await session.scalars(players)).all():
                    await session.execute(delete(OutboxEvent).where(OutboxEvent.player_ids.contains([str(event_player_id)])))
                inventories = select(Inventory.id).where(Inventory.player_id.in_(players))
                recipes = select(Recipe.id).where(Recipe.code == f"smelt_{suffix}")
                await session.execute(delete(CraftingCommand).where(CraftingCommand.idempotency_key.in_(keys)))
                await session.execute(delete(CraftingJob).where(CraftingJob.player_id.in_(players)))
                await session.execute(delete(RecipeInput).where(RecipeInput.recipe_id.in_(recipes)))
                await session.execute(delete(RecipeOutput).where(RecipeOutput.recipe_id.in_(recipes)))
                await session.execute(delete(Recipe).where(Recipe.code == f"smelt_{suffix}"))
                await session.execute(delete(InventoryStack).where(InventoryStack.inventory_id.in_(inventories)))
                await session.execute(delete(Inventory).where(Inventory.player_id.in_(players)))
                await session.execute(delete(Player).where(Player.username == f"craft_{suffix}"))
                await session.execute(delete(ItemTemplate).where(ItemTemplate.code.in_([
                    f"{name}_{suffix}" for name in ("ore", "coal", "ingot", "slag")
                ])))
        finally:
            await engine.dispose()
