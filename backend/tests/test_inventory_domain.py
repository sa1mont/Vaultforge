import unittest
from uuid import UUID

from app.modules.inventory.domain import (
    Allocation, InventoryError, MovePlan, SlotState, plan_add, plan_move,
)


IRON = UUID(int=1)
WOOD = UUID(int=2)


class InventoryDomainTests(unittest.TestCase):
    def test_empty_inventory(self):
        self.assertEqual(plan_add([], IRON, 3, 10, 15), [
            Allocation(0, 10), Allocation(1, 5),
        ])

    def test_fill_partial_stack_before_empty_slots(self):
        before = [SlotState(2, IRON, 7)]
        self.assertEqual(plan_add(before, IRON, 4, 10, 8), [
            Allocation(2, 3), Allocation(0, 5),
        ])
        self.assertEqual(before, [SlotState(2, IRON, 7)])

    def test_fill_multiple_partial_stacks_in_slot_order(self):
        self.assertEqual(plan_add(
            [SlotState(2, IRON, 6), SlotState(0, IRON, 9)],
            IRON, 4, 10, 5,
        ), [Allocation(0, 1), Allocation(2, 4)])

    def test_other_template_does_not_merge(self):
        self.assertEqual(plan_add([SlotState(0, WOOD, 4)], IRON, 2, 10, 7), [
            Allocation(1, 7),
        ])

    def test_nonstackable_items_take_separate_slots(self):
        self.assertEqual(plan_add([], IRON, 3, 1, 3), [
            Allocation(0, 1), Allocation(1, 1), Allocation(2, 1),
        ])

    def test_insufficient_capacity_does_not_mutate_input(self):
        before = [SlotState(0, IRON, 6)]
        with self.assertRaises(InventoryError) as caught:
            plan_add(before, IRON, 1, 10, 5)
        self.assertEqual(caught.exception.code, "inventory_full")
        self.assertEqual(before, [SlotState(0, IRON, 6)])

    def test_invalid_slot_is_rejected(self):
        with self.assertRaises(InventoryError) as caught:
            plan_add([SlotState(3, IRON, 1)], IRON, 3, 10, 1)
        self.assertEqual(caught.exception.code, "invalid_inventory_state")

    def test_duplicate_slots_are_rejected(self):
        with self.assertRaises(InventoryError) as caught:
            plan_add([SlotState(0, IRON, 1), SlotState(0, WOOD, 1)], IRON, 3, 10, 1)
        self.assertEqual(caught.exception.code, "invalid_inventory_state")

    def test_split(self):
        self.assertEqual(plan_move(SlotState(0, IRON, 10), None, 4, 10), MovePlan(6, 4))

    def test_merge(self):
        self.assertEqual(plan_move(
            SlotState(0, IRON, 4), SlotState(1, IRON, 6), 4, 10,
        ), MovePlan(0, 10))

    def test_insufficient_source(self):
        with self.assertRaises(InventoryError) as caught:
            plan_move(SlotState(0, IRON, 4), None, 5, 10)
        self.assertEqual(caught.exception.code, "insufficient_quantity")

    def test_stack_limit(self):
        with self.assertRaises(InventoryError) as caught:
            plan_move(SlotState(0, IRON, 4), SlotState(1, IRON, 7), 4, 10)
        self.assertEqual(caught.exception.code, "stack_limit")

    def test_different_template(self):
        with self.assertRaises(InventoryError) as caught:
            plan_move(SlotState(0, IRON, 4), SlotState(1, WOOD, 4), 1, 10)
        self.assertEqual(caught.exception.code, "slot_occupied")


if __name__ == "__main__":
    unittest.main()
