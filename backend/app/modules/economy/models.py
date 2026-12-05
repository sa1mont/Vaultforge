from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint,
    String, UniqueConstraint, Uuid, func, text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.modules.economy.domain import MAX_BALANCE


class Currency(Base):
    __tablename__ = "currencies"
    __table_args__ = (
        CheckConstraint("code ~ '^[a-z][a-z0-9_]{1,15}$'", name="code_format"),
    )

    code: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)


class Wallet(Base):
    __tablename__ = "wallets"
    __table_args__ = (
        UniqueConstraint("player_id", "currency_code", name="uq_wallets_player_currency"),
        # Required by the composite foreign keys in the journal.
        UniqueConstraint("id", "currency_code", name="uq_wallets_id_currency"),
        CheckConstraint(f"balance BETWEEN 0 AND {MAX_BALANCE}", name="balance_range"),
        CheckConstraint("version >= 0", name="version_nonnegative"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    player_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("players.id", ondelete="RESTRICT"), nullable=False,
    )
    currency_code: Mapped[str] = mapped_column(
        String(16), ForeignKey("currencies.code", ondelete="RESTRICT"), nullable=False,
    )
    balance: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=text("0"),
    )
    version: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default=text("0"),
    )


class EconomyTransaction(Base):
    __tablename__ = "economy_transactions"
    __table_args__ = (
        UniqueConstraint("id", "currency_code", name="uq_economy_tx_id_currency"),
        ForeignKeyConstraint(
            ["source_wallet_id", "currency_code"],
            ["wallets.id", "wallets.currency_code"],
            ondelete="RESTRICT", name="fk_economy_tx_source_currency",
        ),
        ForeignKeyConstraint(
            ["target_wallet_id", "currency_code"],
            ["wallets.id", "wallets.currency_code"],
            ondelete="RESTRICT", name="fk_economy_tx_target_currency",
        ),
        CheckConstraint(f"amount BETWEEN 1 AND {MAX_BALANCE}", name="amount_range"),
        CheckConstraint(
            "(kind = 'credit' AND source_wallet_id IS NULL AND target_wallet_id IS NOT NULL)"
            " OR (kind = 'debit' AND source_wallet_id IS NOT NULL AND target_wallet_id IS NULL)"
            " OR (kind = 'transfer' AND source_wallet_id IS NOT NULL"
            " AND target_wallet_id IS NOT NULL AND source_wallet_id <> target_wallet_id)",
            name="operation_shape",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    idempotency_key: Mapped[UUID] = mapped_column(Uuid, nullable=False, unique=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    currency_code: Mapped[str] = mapped_column(
        String(16), ForeignKey("currencies.code", ondelete="RESTRICT"),
        nullable=False, index=True,
    )
    amount: Mapped[int] = mapped_column(BigInteger, nullable=False)
    source_wallet_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    target_wallet_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False,
    )


class LedgerEntry(Base):
    __tablename__ = "ledger_entries"
    __table_args__ = (
        UniqueConstraint("transaction_id", "wallet_id", name="uq_ledger_tx_wallet"),
        UniqueConstraint("wallet_id", "wallet_version", name="uq_ledger_wallet_version"),
        CheckConstraint("wallet_version > 0", name="version_positive"),
        ForeignKeyConstraint(
            ["transaction_id", "currency_code"],
            ["economy_transactions.id", "economy_transactions.currency_code"],
            ondelete="RESTRICT", name="fk_ledger_tx_currency",
        ),
        ForeignKeyConstraint(
            ["wallet_id", "currency_code"],
            ["wallets.id", "wallets.currency_code"],
            ondelete="RESTRICT", name="fk_ledger_wallet_currency",
        ),
        CheckConstraint(
            f"delta BETWEEN -{MAX_BALANCE} AND {MAX_BALANCE} AND delta <> 0",
            name="delta_range",
        ),
        CheckConstraint(
            f"balance_after BETWEEN 0 AND {MAX_BALANCE}",
            name="balance_after_range",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    transaction_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    wallet_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    wallet_version: Mapped[int] = mapped_column(BigInteger, nullable=False)
    currency_code: Mapped[str] = mapped_column(String(16), nullable=False)
    delta: Mapped[int] = mapped_column(BigInteger, nullable=False)
    balance_after: Mapped[int] = mapped_column(BigInteger, nullable=False)
