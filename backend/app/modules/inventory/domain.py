"""Pure inventory business rules: no database or HTTP imports."""

from dataclasses import dataclass
from uuid import UUID


class InventoryError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


@dataclass(frozen=True)
class SlotState:
    slot_index: int
    item_template_id: UUID
    quantity: int


@dataclass(frozen=True)
class Allocation:
    slot_index: int
    quantity: int  # delta to add to that slot


@dataclass(frozen=True)
class MovePlan:
    source_remaining: int
    target_total: int


def plan_add(
    stacks: list[SlotState],
    item_template_id: UUID,
    capacity: int,
    max_stack: int,
    quantity: int,
) -> list[Allocation]:
    """Fill matching stacks first, then empty slots. Never mutate input."""
    if capacity < 1 or max_stack < 1 or quantity < 1:
        raise ValueError("Invalid allocation arguments")

    occupied: dict[int, SlotState] = {}
    for stack in stacks:
        if (
            not 0 <= stack.slot_index < capacity
            or stack.quantity <= 0
            or stack.slot_index in occupied
            or (
                stack.item_template_id == item_template_id
                and stack.quantity > max_stack
            )
        ):
            raise InventoryError(
                "invalid_inventory_state", "Stored inventory violates slot rules"
            )

        occupied[stack.slot_index] = stack

    remaining = quantity
    allocations: list[Allocation] = []

    for stack in sorted(stacks, key=lambda value: value.slot_index):
        if stack.item_template_id != item_template_id:
            continue

        amount = min(remaining, max_stack - stack.quantity)
        if amount > 0:
            allocations.append(Allocation(stack.slot_index, amount))
            remaining -= amount
        if not remaining:
            return allocations

    for index in range(capacity):
        if index in occupied:
            continue
        amount = min(remaining, max_stack)
        allocations.append(Allocation(index, amount))
        remaining -= amount

        if not remaining:
            return allocations

    raise InventoryError("inventory_full", "Not enough space for the entire quantity")


def plan_move(
    source: SlotState,
    target: SlotState | None,
    quantity: int,
    max_stack: int,
) -> MovePlan:
    if quantity < 1 or max_stack < 1:
        raise ValueError("Invalid move arguments")

    if not 1 <= source.quantity <= max_stack:
        raise InventoryError("invalid_inventory_state", "Source stack is invalid")

    if quantity > source.quantity:
        raise InventoryError("insufficient_quantity", "Source stack has fewer items")

    if target is not None and target.item_template_id != source.item_template_id:
        raise InventoryError("slot_occupied", "Destination contains another item")

    if target is not None and not 1 <= target.quantity <= max_stack:
        raise InventoryError("invalid_inventory_state", "Destination stack is invalid")

    target_total = (target.quantity if target else 0) + quantity
    if target_total > max_stack:
        raise InventoryError("stack_limit", "Destination stack would exceed max_stack")

    return MovePlan(
        source_remaining=source.quantity - quantity,
        target_total=target_total,
    )


def plan_remove_requirements(
    stacks: list[SlotState],
    requirements: dict[UUID, int],
    capacity: int,
) -> list[Allocation]:
    """Plan an all-or-nothing withdrawal across slots, ordered by slot index.

    Allocation.quantity represents a positive quantity to remove.
    """
    if capacity < 1 or not requirements or any(
        type(quantity) is not int or quantity <= 0 for quantity in requirements.values()
    ):
        raise ValueError("Invalid withdrawal requirements")
    occupied: set[int] = set()
    for stack in stacks:
        if (
            not 0 <= stack.slot_index < capacity
            or stack.quantity <= 0
            or stack.slot_index in occupied
        ):
            raise InventoryError("invalid_inventory_state", "Stored inventory violates slot rules")
        occupied.add(stack.slot_index)

    remaining = dict(requirements)
    allocations: list[Allocation] = []
    for stack in sorted(stacks, key=lambda value: value.slot_index):
        amount = min(stack.quantity, remaining.get(stack.item_template_id, 0))
        if amount:
            allocations.append(Allocation(stack.slot_index, amount))
            remaining[stack.item_template_id] -= amount

    if any(remaining.values()):
        raise InventoryError("insufficient_materials", "Not enough materials for the full recipe")
    return allocations
