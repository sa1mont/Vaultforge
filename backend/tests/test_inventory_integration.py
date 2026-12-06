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
from app.modules.inventory.domain import InventoryError
from app.modules.inventory.models import Inventory, InventoryStack
from app.modules.inventory.schemas import WarehouseCreate
from app.modules.inventory.service import (
    add_items, create_warehouse, get_inventory, move_items, remove_items,
)
from app.modules.players.models import Player
from app.modules.players.service import create_player


def require_test_database():
    if not get_settings().postgres_db.endswith("_test"):
        pytest.skip("Use a dedicated migrated database ending in _test")


def quantities(view):
    return {slot.slot_index: slot.quantity for slot in view.slots}


def iron_template(code):
    return ItemTemplateCreate(
        code=code, name="Iron ore", rarity="common", max_stack=10,
    )


@pytest.mark.integration
@pytest.mark.asyncio
async def test_inventory_operations_and_atomic_capacity_limit():
    require_test_database()
    suffix = uuid4().hex[:16]

    try:
        async with engine.connect() as connection:
            outer = await connection.begin()
            try:
                async with AsyncSession(
                    bind=connection,
                    join_transaction_mode="create_savepoint",
                    expire_on_commit=False,
                ) as session:
                    player = await create_player(session, f"test_inv_{suffix}")
                    item = await create_template(session, iron_template(f"iron_{suffix}"))
                    warehouse = await create_warehouse(session, WarehouseCreate(
                        player_id=player.id, capacity=1,
                    ))
                    bag = player.inventory.id

                    added = await add_items(session, bag, item.id, 15)
                    assert quantities(added) == {0: 10, 1: 5}

                    filled = await add_items(session, bag, item.id, 3)
                    assert quantities(filled) == {0: 10, 1: 8}

                    split = await move_items(session, bag, 1, bag, 2, 2)
                    assert quantities(split.source) == {0: 10, 1: 6, 2: 2}

                    merged = await move_items(session, bag, 2, bag, 1, 2)
                    assert quantities(merged.source) == {0: 10, 1: 8}

                    moved = await move_items(session, bag, 0, warehouse.id, 0, 4)
                    assert quantities(moved.source) == {0: 6, 1: 8}
                    assert quantities(moved.target) == {0: 4}

                    # Six units could fit, seven cannot. No partial addition.
                    with pytest.raises(InventoryError) as caught:
                        await add_items(session, warehouse.id, item.id, 7)
                    assert caught.value.code == "inventory_full"

                    unchanged = await get_inventory(session, warehouse.id)
                    assert quantities(unchanged) == {0: 4}
                    # End the read transaction before the next service call.
                    await session.rollback()

                    removed = await remove_items(session, warehouse.id, 0, 4)
                    assert removed.used_slots == 0

                    other = await create_player(session, f"test_other_{suffix}")
                    with pytest.raises(InventoryError) as caught:
                        await move_items(session, bag, 0, other.inventory.id, 0, 1)
                    assert caught.value.code == "different_owner"
            finally:
                if outer.is_active:
                    await outer.rollback()
    finally:
        await engine.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_concurrent_additions_to_single_slot():
    require_test_database()
    suffix = uuid4().hex[:16]
    username = f"test_race_{suffix}"
    code = f"iron_race_{suffix}"

    try:
        async with SessionLocal() as session:
            player = await create_player(session, username)
            item = await create_template(session, iron_template(code))
            warehouse = await create_warehouse(session, WarehouseCreate(
                player_id=player.id, capacity=1,
            ))

        async def contender():
            async with SessionLocal() as session:
                try:
                    await add_items(session, warehouse.id, item.id, 8)
                    return "success"
                except InventoryError as error:
                    return error.code

        results = await asyncio.gather(contender(), contender())
        assert sorted(results) == ["inventory_full", "success"]

        async with SessionLocal() as session:
            result = await get_inventory(session, warehouse.id)
            assert quantities(result) == {0: 8}

    finally:
        try:
            # Only remove synthetic data created specifically for this test.
            async with SessionLocal.begin() as session:
                players = select(Player.id).where(Player.username == username)
                for event_player_id in (await session.scalars(players)).all():
                    await session.execute(delete(OutboxEvent).where(OutboxEvent.player_ids.contains([str(event_player_id)])))
                inventories = select(Inventory.id).where(Inventory.player_id.in_(players))
                await session.execute(delete(InventoryStack).where(
                    InventoryStack.inventory_id.in_(inventories)
                ))
                await session.execute(delete(Inventory).where(Inventory.player_id.in_(players)))
                await session.execute(delete(Player).where(Player.username == username))
                await session.execute(delete(ItemTemplate).where(ItemTemplate.code == code))
        finally:
            await engine.dispose()
