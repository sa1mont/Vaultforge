from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, Integer, String, Uuid, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ItemTemplate(Base):
    __tablename__ = "item_templates"
    __table_args__ = (
        CheckConstraint(
            "rarity IN ('common', 'rare', 'epic', 'legendary')",
            name="rarity",
        ),
        CheckConstraint("max_stack BETWEEN 1 AND 100000", name="max_stack_range"),
        CheckConstraint("jsonb_typeof(attributes) = 'object'", name="attributes_object"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    rarity: Mapped[str] = mapped_column(String(16), nullable=False)
    max_stack: Mapped[int] = mapped_column(Integer, nullable=False)
    attributes: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb"),
    )
