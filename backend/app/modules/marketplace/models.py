from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint,
    Integer, String, UniqueConstraint, Uuid, func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.modules.economy.domain import MAX_BALANCE
from app.modules.marketplace.domain import MAX_LISTING_QUANTITY


class MarketListing(Base):
    __tablename__ = "market_listings"
    __table_args__ = (
        UniqueConstraint("id", "currency_code", name="uq_market_listing_id_currency"),
        ForeignKeyConstraint(
            ["seller_wallet_id", "currency_code"],
            ["wallets.id", "wallets.currency_code"],
            ondelete="RESTRICT", name="fk_market_listing_wallet_currency",
        ),
        CheckConstraint(
            f"initial_quantity BETWEEN 1 AND {MAX_LISTING_QUANTITY}",
            name="initial_quantity_range",
        ),
        CheckConstraint(
            "remaining_quantity BETWEEN 0 AND initial_quantity", name="remaining_quantity_range",
        ),
        CheckConstraint(
            f"price_per_unit BETWEEN 1 AND {MAX_BALANCE}", name="unit_price_range",
        ),
        CheckConstraint(
            f"initial_quantity * price_per_unit <= {MAX_BALANCE}", name="total_price_limit",
        ),
        CheckConstraint(
            "(status = 'active' AND remaining_quantity > 0)"
            " OR (status IN ('sold', 'cancelled') AND remaining_quantity = 0)",
            name="status_shape",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    seller_player_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("players.id", ondelete="RESTRICT"), nullable=False, index=True,
    )
    seller_wallet_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    source_inventory_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("inventories.id", ondelete="RESTRICT"), nullable=False,
    )
    item_template_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("item_templates.id", ondelete="RESTRICT"), nullable=False, index=True,
    )
    currency_code: Mapped[str] = mapped_column(String(16), nullable=False)
    initial_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    remaining_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    price_per_unit: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )


class MarketPurchase(Base):
    __tablename__ = "market_purchases"
    __table_args__ = (
        ForeignKeyConstraint(
            ["listing_id", "currency_code"], ["market_listings.id", "market_listings.currency_code"],
            ondelete="RESTRICT", name="fk_market_purchase_listing_currency",
        ),
        ForeignKeyConstraint(
            ["buyer_wallet_id", "currency_code"], ["wallets.id", "wallets.currency_code"],
            ondelete="RESTRICT", name="fk_market_purchase_wallet_currency",
        ),
        ForeignKeyConstraint(
            ["economy_transaction_id", "currency_code"],
            ["economy_transactions.id", "economy_transactions.currency_code"],
            ondelete="RESTRICT", name="fk_market_purchase_tx_currency",
        ),
        CheckConstraint(
            f"quantity BETWEEN 1 AND {MAX_LISTING_QUANTITY}", name="quantity_range",
        ),
        CheckConstraint(
            f"price_per_unit BETWEEN 1 AND {MAX_BALANCE}", name="unit_price_range",
        ),
        CheckConstraint(
            f"total_price BETWEEN 1 AND {MAX_BALANCE} AND total_price = quantity * price_per_unit",
            name="total_price",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    listing_id: Mapped[UUID] = mapped_column(Uuid, nullable=False, index=True)
    buyer_player_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("players.id", ondelete="RESTRICT"), nullable=False, index=True,
    )
    buyer_inventory_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("inventories.id", ondelete="RESTRICT"), nullable=False,
    )
    buyer_wallet_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    currency_code: Mapped[str] = mapped_column(String(16), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    price_per_unit: Mapped[int] = mapped_column(BigInteger, nullable=False)
    total_price: Mapped[int] = mapped_column(BigInteger, nullable=False)
    economy_transaction_id: Mapped[UUID] = mapped_column(Uuid, nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )


class MarketCommand(Base):
    __tablename__ = "market_commands"
    __table_args__ = (
        CheckConstraint("kind IN ('list', 'buy', 'cancel')", name="kind"),
        CheckConstraint("jsonb_typeof(request_data) = 'object'", name="request_object"),
        CheckConstraint(
            "response_data IS NULL OR jsonb_typeof(response_data) = 'object'",
            name="response_object",
        ),
    )

    idempotency_key: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    request_data: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    response_data: Mapped[dict[str, Any] | None] = mapped_column(
        JSONB(none_as_null=True), nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )
