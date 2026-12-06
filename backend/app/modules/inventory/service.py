from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.events.service import emit_event

from app.modules.catalog.models import ItemTemplate
from app.modules.inventory.domain import (
    InventoryError, SlotState, plan_add, plan_move, plan_remove_requirements,
)
from app.modules.inventory.models import Inventory, InventoryStack
from app.modules.inventory.schemas import (
    InventoryRead, InventorySummary, MoveItemsResult, StackRead, WarehouseCreate,
)
from app.modules.players.models import Player


def _summary(inventory: Inventory) -> InventorySummary:
    return InventorySummary.model_validate(inventory)


def _slot_state(stack: InventoryStack) -> SlotState:
    return SlotState(stack.slot_index, stack.item_template_id, stack.quantity)


async def lock_inventories(
    session: AsyncSession, *inventory_ids: UUID,
) -> dict[UUID, Inventory]:
    """Every inventory write takes the same lock, in UUID order."""
    locked = {}
    for inventory_id in sorted(set(inventory_ids), key=lambda value: value.int):
        statement = (
            select(Inventory)
            .where(Inventory.id == inventory_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        inventory = (await session.scalars(statement)).one_or_none()
        if inventory is None:
            raise InventoryError("inventory_not_found", "Inventory not found")
        locked[inventory_id] = inventory
    return locked


def _check_slot(inventory: Inventory, slot_index: int) -> None:
    if not 0 <= slot_index < inventory.capacity:
        raise InventoryError("slot_out_of_range", "Slot is outside inventory capacity")


async def _get_template(session: AsyncSession, item_id: UUID) -> ItemTemplate:
    item = await session.get(ItemTemplate, item_id)
    if item is None:
        raise InventoryError("item_not_found", "Item template not found")
    return item


async def _get_stack(
    session: AsyncSession, inventory_id: UUID, slot_index: int,
) -> InventoryStack | None:
    statement = (
        select(InventoryStack)
        .where(
            InventoryStack.inventory_id == inventory_id,
            InventoryStack.slot_index == slot_index,
        )
        .execution_options(populate_existing=True)
    )
    return (await session.scalars(statement)).one_or_none()


async def get_inventory(
    session: AsyncSession, inventory_id: UUID,
) -> InventoryRead:
    # Single SELECT gives one consistent read snapshot, including empty bags.
    statement = (
        select(Inventory, InventoryStack, ItemTemplate)
        .select_from(Inventory)
        .outerjoin(InventoryStack, InventoryStack.inventory_id == Inventory.id)
        .outerjoin(ItemTemplate, ItemTemplate.id == InventoryStack.item_template_id)
        .where(Inventory.id == inventory_id)
        .order_by(InventoryStack.slot_index)
        .execution_options(populate_existing=True)
    )
    rows = (await session.execute(statement)).all()

    if not rows:
        raise InventoryError("inventory_not_found", "Inventory not found")

    inventory = rows[0][0]
    slots = []
    for _, stack, item in rows:
        if stack is None:
            continue
        if item is None:
            raise InventoryError("invalid_inventory_state", "Stack template is missing")
        slots.append(StackRead(
            id=stack.id,
            slot_index=stack.slot_index,
            item_template_id=item.id,
            code=item.code,
            name=item.name,
            rarity=item.rarity,
            max_stack=item.max_stack,
            quantity=stack.quantity,
        ))

    return InventoryRead(
        **_summary(inventory).model_dump(),
        used_slots=len(slots),
        slots=slots,
    )


async def list_inventories(
    session: AsyncSession, player_id: UUID,
) -> list[InventorySummary]:
    if await session.get(Player, player_id) is None:
        raise InventoryError("player_not_found", "Player not found")

    rows = (await session.scalars(
        select(Inventory)
        .where(Inventory.player_id == player_id)
        .order_by(Inventory.kind)
    )).all()

    return [_summary(inventory) for inventory in rows]


async def create_warehouse(
    session: AsyncSession, body: WarehouseCreate,
) -> InventoryRead:
    async with session.begin():
        if await session.get(Player, body.player_id) is None:
            raise InventoryError("player_not_found", "Player not found")

        statement = (
            insert(Inventory)
            .values(
                id=uuid4(), player_id=body.player_id,
                kind=body.kind, capacity=body.capacity,
            )
            .on_conflict_do_nothing(
                index_elements=[Inventory.player_id, Inventory.kind]
            )
            .returning(Inventory)
        )
        inventory = (await session.execute(statement)).scalar_one_or_none()

        if inventory is None:
            raise InventoryError("warehouse_exists", "Player already has a warehouse")

        emit_event(session, "inventory.created", "inventory", inventory.id, [inventory.player_id], {
            "inventory_ids": [str(inventory.id)], "kind": inventory.kind,
        })
        result = InventoryRead(
            **_summary(inventory).model_dump(), used_slots=0, slots=[],
        )
    return result


async def add_items_in_transaction(
    session: AsyncSession, inventory: Inventory,
    item_template_id: UUID, quantity: int,
) -> None:
    """Caller must already own the transaction and inventory row lock."""
    if not session.in_transaction():
        raise RuntimeError("Inventory mutation requires an active transaction")

    inventory_id = inventory.id
    item = await _get_template(session, item_template_id)

    statement = (
        select(InventoryStack)
        .where(InventoryStack.inventory_id == inventory_id)
        .order_by(InventoryStack.slot_index)
        .execution_options(populate_existing=True)
    )
    stacks = (await session.scalars(statement)).all()
    by_slot = {stack.slot_index: stack for stack in stacks}

    allocations = plan_add(
        [_slot_state(stack) for stack in stacks],
        item.id, inventory.capacity, item.max_stack, quantity,
    )

    for allocation in allocations:
        existing = by_slot.get(allocation.slot_index)
        if existing is not None:
            existing.quantity += allocation.quantity
        else:
            session.add(InventoryStack(
                inventory_id=inventory_id,
                item_template_id=item.id,
                slot_index=allocation.slot_index,
                quantity=allocation.quantity,
            ))

    await session.flush()
    emit_event(session, "inventory.changed", "inventory", inventory.id, [inventory.player_id], {
        "operation": "add", "inventory_ids": [str(inventory.id)],
        "item_template_id": str(item_template_id), "quantity": quantity,
    })


async def remove_items_in_transaction(
    session: AsyncSession, inventory: Inventory,
    slot_index: int, quantity: int,
) -> UUID:
    """Remove a quantity from an already locked slot and return its template ID."""
    if not session.in_transaction():
        raise RuntimeError("Inventory mutation requires an active transaction")
    if quantity <= 0:
        raise ValueError("Quantity must be positive")

    _check_slot(inventory, slot_index)
    stack = await _get_stack(session, inventory.id, slot_index)

    if stack is None:
        raise InventoryError("slot_empty", "Source slot is empty")
    if quantity > stack.quantity:
        raise InventoryError("insufficient_quantity", "Source stack has fewer items")

    item_id = stack.item_template_id

    if quantity == stack.quantity:
        await session.delete(stack)
    else:
        stack.quantity -= quantity

    await session.flush()
    emit_event(session, "inventory.changed", "inventory", inventory.id, [inventory.player_id], {
        "operation": "remove", "inventory_ids": [str(inventory.id)],
        "item_template_id": str(item_id), "quantity": quantity,
    })
    return item_id



async def remove_requirements_in_transaction(
    session: AsyncSession, inventory: Inventory,
    requirements: dict[UUID, int],
) -> None:
    """Caller owns the transaction and inventory lock; consume all requirements or none."""
    if not session.in_transaction():
        raise RuntimeError("Inventory mutation requires an active transaction")
    statement = (
        select(InventoryStack)
        .where(InventoryStack.inventory_id == inventory.id)
        .order_by(InventoryStack.slot_index)
        .execution_options(populate_existing=True)
    )
    stacks = (await session.scalars(statement)).all()
    by_slot = {stack.slot_index: stack for stack in stacks}
    allocations = plan_remove_requirements(
        [_slot_state(stack) for stack in stacks], requirements, inventory.capacity,
    )
    for allocation in allocations:
        stack = by_slot[allocation.slot_index]
        if allocation.quantity == stack.quantity:
            await session.delete(stack)
        else:
            stack.quantity -= allocation.quantity
    await session.flush()
    emit_event(session, "inventory.changed", "inventory", inventory.id, [inventory.player_id], {
        "operation": "reserve_materials", "inventory_ids": [str(inventory.id)],
        "materials": [{"item_template_id": str(key), "quantity": quantity} for key, quantity in requirements.items()],
    })


async def add_items(
    session: AsyncSession, inventory_id: UUID,
    item_template_id: UUID, quantity: int,
) -> InventoryRead:
    async with session.begin():
        inventory = (await lock_inventories(session, inventory_id))[inventory_id]
        await add_items_in_transaction(session, inventory, item_template_id, quantity)
        result = await get_inventory(session, inventory_id)

    return result


async def remove_items(
    session: AsyncSession, inventory_id: UUID,
    slot_index: int, quantity: int,
) -> InventoryRead:
    async with session.begin():
        inventory = (await lock_inventories(session, inventory_id))[inventory_id]
        await remove_items_in_transaction(session, inventory, slot_index, quantity)
        result = await get_inventory(session, inventory_id)

    return result


async def move_items(
    session: AsyncSession, source_inventory_id: UUID,
    source_slot: int, target_inventory_id: UUID,
    target_slot: int, quantity: int,
) -> MoveItemsResult:
    async with session.begin():
        locked = await lock_inventories(
            session, source_inventory_id, target_inventory_id,
        )
        source_inventory = locked[source_inventory_id]
        target_inventory = locked[target_inventory_id]

        if source_inventory.player_id != target_inventory.player_id:
            raise InventoryError(
                "different_owner", "Direct transfers between players are not allowed"
            )

        _check_slot(source_inventory, source_slot)
        _check_slot(target_inventory, target_slot)

        if source_inventory_id == target_inventory_id and source_slot == target_slot:
            raise InventoryError("same_slot", "Source and destination must differ")

        source = await _get_stack(session, source_inventory_id, source_slot)
        target = await _get_stack(session, target_inventory_id, target_slot)

        if source is None:
            raise InventoryError("slot_empty", "Source slot is empty")

        item = await _get_template(session, source.item_template_id)

        movement = plan_move(
            _slot_state(source),
            _slot_state(target) if target else None,
            quantity,
            item.max_stack,
        )

        if target is None:
            session.add(InventoryStack(
                inventory_id=target_inventory_id,
                item_template_id=item.id,
                slot_index=target_slot,
                quantity=movement.target_total,
            ))
        else:
            target.quantity = movement.target_total

        if movement.source_remaining == 0:
            await session.delete(source)
        else:
            source.quantity = movement.source_remaining

        await session.flush()
        emit_event(session, "inventory.changed", "inventory", source_inventory.id, [source_inventory.player_id], {
            "operation": "move", "inventory_ids": sorted({str(source_inventory_id), str(target_inventory_id)}),
            "item_template_id": str(item.id), "quantity": quantity,
        })
        source_view = await get_inventory(session, source_inventory_id)
        target_view = (
            source_view if source_inventory_id == target_inventory_id
            else await get_inventory(session, target_inventory_id)
        )
        result = MoveItemsResult(source=source_view, target=target_view)

    return result
