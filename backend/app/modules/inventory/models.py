from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, ForeignKey, Integer, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class Inventory(Base):
    __tablename__ = "inventories"
    __table_args__ = (
        UniqueConstraint("player_id", "kind", name="uq_inventories_player_kind"),
        CheckConstraint("kind IN ('bag', 'warehouse')", name="kind"),
        CheckConstraint("capacity BETWEEN 1 AND 500", name="capacity_range"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    player_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("players.id", ondelete="RESTRICT"), nullable=False,
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    capacity: Mapped[int] = mapped_column(Integer, nullable=False)


class InventoryStack(Base):
    __tablename__ = "inventory_stacks"
    __table_args__ = (
        UniqueConstraint("inventory_id", "slot_index", name="uq_inventory_stacks_slot"),
        CheckConstraint("slot_index >= 0", name="slot_nonnegative"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    inventory_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("inventories.id", ondelete="RESTRICT"), nullable=False,
    )
    item_template_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("item_templates.id", ondelete="RESTRICT"), nullable=False, index=True,
    )
    slot_index: Mapped[int] = mapped_column(Integer, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
