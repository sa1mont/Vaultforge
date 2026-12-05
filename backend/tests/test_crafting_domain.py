import random
import unittest
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.modules.crafting.domain import (
    CraftingError, Material, calculate_ready_at, check_settlement, plan_craft,
)
from app.modules.crafting.schemas import JobStart, RecipeCreate
from app.modules.inventory.domain import (
    Allocation, InventoryError, SlotState, plan_remove_requirements,
)
from pydantic import ValidationError


class CraftingDomainTests(unittest.TestCase):
    def setUp(self):
        self.ore, self.coal, self.ingot = uuid4(), uuid4(), uuid4()
        self.inputs = (Material(self.ore, 3), Material(self.coal, 1))
        self.outputs = (Material(self.ingot, 1),)
        self.now = datetime(2026, 12, 5, tzinfo=timezone.utc)

    def assert_code(self, code, func, *args):
        with self.assertRaises(CraftingError) as caught:
            func(*args)
        self.assertEqual(caught.exception.code, code)

    def test_batch_plan(self):
        plan = plan_craft(self.inputs, self.outputs, 30, 5)
        self.assertEqual({m.item_template_id: m.quantity for m in plan.inputs}, {self.ore: 15, self.coal: 5})
        self.assertEqual(plan.outputs, (Material(self.ingot, 5),))
        self.assertEqual(plan.duration_seconds, 150)

    def test_duplicate_materials(self):
        self.assert_code("duplicate_material", plan_craft, (self.inputs[0], self.inputs[0]), self.outputs, 1, 1)
        self.assert_code("duplicate_material", plan_craft, self.inputs, self.outputs * 2, 1, 1)

    def test_empty_side(self):
        self.assert_code("invalid_recipe", plan_craft, (), self.outputs, 1, 1)
        self.assert_code("invalid_recipe", plan_craft, self.inputs, (), 1, 1)

    def test_quantity_validation(self):
        for quantity in (0, -1, 100001, True, 1.5):
            self.assert_code("invalid_recipe", plan_craft, (Material(self.ore, quantity),), self.outputs, 1, 1)

    def test_invalid_duration(self):
        for duration in (0, -1, 3601, True):
            self.assert_code("invalid_recipe", plan_craft, self.inputs, self.outputs, duration, 1)

    def test_invalid_batch(self):
        for batch in (0, -1, 101, True):
            self.assert_code("invalid_batch", plan_craft, self.inputs, self.outputs, 1, batch)

    def test_duration_limit(self):
        self.assertEqual(plan_craft(self.inputs, self.outputs, 3600, 24).duration_seconds, 86400)
        self.assert_code("batch_limit", plan_craft, self.inputs, self.outputs, 3600, 25)

    def test_quantity_limit(self):
        inputs = (Material(self.ore, 100000),)
        self.assertEqual(plan_craft(inputs, self.outputs, 1, 10).inputs[0].quantity, 1000000)
        self.assert_code("batch_limit", plan_craft, inputs, self.outputs, 1, 11)

    def test_ready_at(self):
        self.assertEqual(calculate_ready_at(self.now, 150), self.now + timedelta(seconds=150))

    def test_early_completion(self):
        self.assert_code("job_not_ready", check_settlement, "pending", "complete", self.now + timedelta(seconds=1), self.now)

    def test_completion_at_deadline(self):
        check_settlement("pending", "complete", self.now, self.now)

    def test_cancel_before_or_after_deadline(self):
        for now in (self.now - timedelta(seconds=1), self.now + timedelta(seconds=1)):
            check_settlement("pending", "cancel", self.now, now)

    def test_terminal_statuses(self):
        for status in ("completed", "cancelled"):
            for action in ("complete", "cancel"):
                self.assert_code("job_inactive", check_settlement, status, action, self.now, self.now)

    def test_strict_json_input(self):
        body = dict(recipe_id=uuid4(), source_inventory_id=uuid4(), idempotency_key=uuid4(), batch_size=1)
        self.assertEqual(JobStart(**body).batch_size, 1)
        for bad in (True, "2", 0, 101):
            with self.assertRaises(ValidationError):
                JobStart(**{**body, "batch_size": bad})
        with self.assertRaises(ValidationError):
            RecipeCreate(code="bad recipe", name="Recipe", duration_seconds=1, inputs=[], outputs=[])


class WithdrawalTests(unittest.TestCase):
    def setUp(self):
        self.ore, self.coal, self.other = uuid4(), uuid4(), uuid4()

    def test_distributed_materials(self):
        stacks = [SlotState(4, self.ore, 5), SlotState(1, self.ore, 3), SlotState(2, self.coal, 4)]
        result = plan_remove_requirements(stacks, {self.ore: 6, self.coal: 2}, 5)
        self.assertEqual(result, [Allocation(1, 3), Allocation(2, 2), Allocation(4, 3)])
        self.assertEqual([s.quantity for s in stacks], [5, 3, 4])

    def test_missing_material_no_partial_mutation(self):
        stacks = [SlotState(0, self.ore, 10), SlotState(2, self.coal, 1)]
        original = stacks[:]
        with self.assertRaises(InventoryError) as caught:
            plan_remove_requirements(stacks, {self.ore: 4, self.coal: 2}, 3)
        self.assertEqual(caught.exception.code, "insufficient_materials")
        self.assertEqual(stacks, original)

    def test_duplicate_slots(self):
        with self.assertRaises(InventoryError) as caught:
            plan_remove_requirements([SlotState(0, self.ore, 1), SlotState(0, self.coal, 1)], {self.ore: 1}, 3)
        self.assertEqual(caught.exception.code, "invalid_inventory_state")

    def test_randomized_withdrawals(self):
        rng = random.Random(42)
        types = [self.ore, self.coal, self.other]
        for _ in range(1000):
            stacks = [SlotState(i, rng.choice(types), rng.randint(1, 20)) for i in range(12)]
            totals = {t: sum(s.quantity for s in stacks if s.item_template_id == t) for t in types}
            requirements = {t: rng.randint(1, n) for t, n in totals.items() if n}
            original = stacks[:]
            plan = plan_remove_requirements(stacks, requirements, 12)
            taken = {t: 0 for t in requirements}
            for a in plan:
                slot = stacks[a.slot_index]
                self.assertLessEqual(a.quantity, slot.quantity)
                taken[slot.item_template_id] += a.quantity
            self.assertEqual(taken, requirements)
            self.assertEqual(stacks, original)
