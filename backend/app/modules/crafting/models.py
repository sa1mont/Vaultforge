from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Uuid, func, text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.modules.crafting.domain import (
    MAX_BATCH_SIZE, MAX_JOB_DURATION, MAX_LINE_QUANTITY, MAX_RECIPE_DURATION,
)


class Recipe(Base):
    __tablename__ = "recipes"
    __table_args__ = (
        CheckConstraint("code ~ '^[a-z0-9_]{2,64}$'", name="code_format"),
        CheckConstraint(f"duration_seconds BETWEEN 1 AND {MAX_RECIPE_DURATION}", name="duration_range"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    duration_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class RecipeInput(Base):
    __tablename__ = "recipe_inputs"
    __table_args__ = (
        CheckConstraint(f"quantity BETWEEN 1 AND {MAX_LINE_QUANTITY}", name="quantity_range"),
    )

    recipe_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("recipes.id", ondelete="RESTRICT"), primary_key=True)
    item_template_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("item_templates.id", ondelete="RESTRICT"), primary_key=True,
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)


class RecipeOutput(Base):
    __tablename__ = "recipe_outputs"
    __table_args__ = (
        CheckConstraint(f"quantity BETWEEN 1 AND {MAX_LINE_QUANTITY}", name="quantity_range"),
    )

    recipe_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("recipes.id", ondelete="RESTRICT"), primary_key=True)
    item_template_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("item_templates.id", ondelete="RESTRICT"), primary_key=True,
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)


class CraftingJob(Base):
    __tablename__ = "crafting_jobs"
    __table_args__ = (
        CheckConstraint(f"batch_size BETWEEN 1 AND {MAX_BATCH_SIZE}", name="batch_range"),
        CheckConstraint(f"duration_seconds BETWEEN 1 AND {MAX_JOB_DURATION}", name="duration_range"),
        CheckConstraint("ready_at = started_at + duration_seconds * INTERVAL '1 second'", name="ready_time"),
        CheckConstraint(
            "(status = 'pending' AND finished_at IS NULL AND settled_inventory_id IS NULL)"
            " OR (status IN ('completed', 'cancelled') AND finished_at IS NOT NULL"
            " AND settled_inventory_id IS NOT NULL AND finished_at >= started_at)",
            name="status_shape",
        ),
        CheckConstraint("status <> 'completed' OR finished_at >= ready_at", name="completed_ready"),
        Index("ix_crafting_jobs_status_ready_at", "status", "ready_at", "id"),
        CheckConstraint("auto_attempts >= 0", name="auto_attempts_nonnegative"),
        CheckConstraint(
            "(status = 'pending' AND next_attempt_at IS NOT NULL AND next_attempt_at >= ready_at)"
            " OR (status IN ('completed', 'cancelled') AND next_attempt_at IS NULL AND dispatch_token IS NULL)",
            name="dispatch_shape",
        ),
        Index("ix_crafting_jobs_dispatch_due", "status", "next_attempt_at", "id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    player_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("players.id", ondelete="RESTRICT"), nullable=False, index=True)
    recipe_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("recipes.id", ondelete="RESTRICT"), nullable=False, index=True)
    source_inventory_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("inventories.id", ondelete="RESTRICT"), nullable=False)
    output_inventory_id: Mapped[UUID] = mapped_column(Uuid, ForeignKey("inventories.id", ondelete="RESTRICT"), nullable=False)
    settled_inventory_id: Mapped[UUID | None] = mapped_column(Uuid, ForeignKey("inventories.id", ondelete="RESTRICT"), nullable=True)
    batch_size: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ready_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    dispatch_token: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    auto_attempts: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default=text("0"), default=0)
    last_auto_error: Mapped[str | None] = mapped_column(String(64), nullable=True)


class CraftingCommand(Base):
    __tablename__ = "crafting_commands"
    __table_args__ = (
        CheckConstraint("kind IN ('start', 'complete', 'cancel')", name="kind"),
        CheckConstraint("jsonb_typeof(request_data) = 'object'", name="request_object"),
        CheckConstraint("response_data IS NULL OR jsonb_typeof(response_data) = 'object'", name="response_object"),
    )

    idempotency_key: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    request_data: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    response_data: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
