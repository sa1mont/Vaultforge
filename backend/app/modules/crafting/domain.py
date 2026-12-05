"""Pure rules for recipes, batches and job transitions."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

MAX_RECIPE_LINES = 20
MAX_LINE_QUANTITY = 100_000
MAX_BATCH_SIZE = 100
MAX_BATCH_LINE_QUANTITY = 1_000_000
MAX_RECIPE_DURATION = 3600
MAX_JOB_DURATION = 86_400

JobStatus = Literal["pending", "completed", "cancelled"]


class CraftingError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


@dataclass(frozen=True)
class Material:
    item_template_id: UUID
    quantity: int


@dataclass(frozen=True)
class CraftPlan:
    inputs: tuple[Material, ...]
    outputs: tuple[Material, ...]
    duration_seconds: int


def validate_lines(lines: tuple[Material, ...]) -> None:
    if not 1 <= len(lines) <= MAX_RECIPE_LINES:
        raise CraftingError("invalid_recipe", "Recipe must have 1 to 20 inputs and outputs")
    if len({line.item_template_id for line in lines}) != len(lines):
        raise CraftingError("duplicate_material", "Item appears more than once on the same recipe side")
    if any(type(line.quantity) is not int or not 1 <= line.quantity <= MAX_LINE_QUANTITY for line in lines):
        raise CraftingError("invalid_recipe", "Recipe quantity is outside allowed bounds")


def plan_craft(
    inputs: tuple[Material, ...], outputs: tuple[Material, ...],
    duration_seconds: int, batch_size: int,
) -> CraftPlan:
    validate_lines(inputs)
    validate_lines(outputs)
    if type(duration_seconds) is not int or not 1 <= duration_seconds <= MAX_RECIPE_DURATION:
        raise CraftingError("invalid_recipe", "Recipe duration must be between 1 and 3600 seconds")
    if type(batch_size) is not int or not 1 <= batch_size <= MAX_BATCH_SIZE:
        raise CraftingError("invalid_batch", "Batch size must be between 1 and 100")
    duration = duration_seconds * batch_size
    if duration > MAX_JOB_DURATION:
        raise CraftingError("batch_limit", "Total crafting duration exceeds 24 hours")

    def scale(lines):
        result = tuple(Material(line.item_template_id, line.quantity * batch_size) for line in lines)
        if any(line.quantity > MAX_BATCH_LINE_QUANTITY for line in result):
            raise CraftingError("batch_limit", "Batch quantity exceeds per-material limit")
        return tuple(sorted(result, key=lambda line: line.item_template_id.int))

    return CraftPlan(scale(inputs), scale(outputs), duration)


def calculate_ready_at(started_at: datetime, duration_seconds: int) -> datetime:
    if started_at.utcoffset() is None or not 1 <= duration_seconds <= MAX_JOB_DURATION:
        raise ValueError("Expected an aware timestamp and a valid duration")
    return started_at + timedelta(seconds=duration_seconds)


def check_settlement(
    status: str, action: Literal["complete", "cancel"],
    ready_at: datetime, now: datetime,
) -> None:
    if status != "pending":
        raise CraftingError("job_inactive", "Crafting job is already settled")
    if action not in ("complete", "cancel"):
        raise ValueError("Unknown settlement action")
    if now.utcoffset() is None or ready_at.utcoffset() is None:
        raise ValueError("Timezone-aware timestamps required")
    if action == "complete" and now < ready_at:
        raise CraftingError("job_not_ready", "Crafting job has not reached its ready time")
