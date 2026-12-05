from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.modules.crafting.domain import (
    JobStatus, MAX_BATCH_SIZE, MAX_LINE_QUANTITY, MAX_RECIPE_DURATION, MAX_RECIPE_LINES,
)


class RecipeMaterial(BaseModel):
    model_config = ConfigDict(extra="forbid", from_attributes=True)
    item_template_id: UUID
    quantity: int = Field(ge=1, le=MAX_LINE_QUANTITY, strict=True)


class RecipeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    code: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9_]+$")
    name: str = Field(min_length=1, max_length=100)
    duration_seconds: int = Field(ge=1, le=MAX_RECIPE_DURATION, strict=True)
    inputs: list[RecipeMaterial] = Field(min_length=1, max_length=MAX_RECIPE_LINES)
    outputs: list[RecipeMaterial] = Field(min_length=1, max_length=MAX_RECIPE_LINES)


class RecipeRead(RecipeCreate):
    id: UUID
    created_at: datetime


class JobStart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recipe_id: UUID
    source_inventory_id: UUID
    output_inventory_id: UUID | None = None
    batch_size: int = Field(default=1, ge=1, le=MAX_BATCH_SIZE, strict=True)
    idempotency_key: UUID


class JobSettle(BaseModel):
    model_config = ConfigDict(extra="forbid")
    inventory_id: UUID | None = None
    idempotency_key: UUID


class JobMaterial(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    item_template_id: UUID
    quantity: int


class JobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    player_id: UUID
    recipe_id: UUID
    source_inventory_id: UUID
    output_inventory_id: UUID
    settled_inventory_id: UUID | None
    batch_size: int
    duration_seconds: int
    status: JobStatus
    started_at: datetime
    ready_at: datetime
    finished_at: datetime | None
    inputs: list[JobMaterial]
    outputs: list[JobMaterial]
    # Defaults keep old v0.5 JSONB receipts readable.
    next_attempt_at: datetime | None = None
    auto_attempts: int = 0
    last_auto_error: str | None = None


class JobResult(BaseModel):
    replayed: bool = False
    job: JobRead


class QueueRead(BaseModel):
    pending: int
    waiting: int
    due: int
    leased: int
    retry_waiting: int
