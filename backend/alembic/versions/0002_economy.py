"""Create currencies, wallets, transactions and ledger entries."""

from alembic import op
import sqlalchemy as sa


revision = "0002_economy"
down_revision = "0001_foundation"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "currencies",
        sa.Column("code", sa.String(16), nullable=False),
        sa.Column("name", sa.String(64), nullable=False),
        sa.PrimaryKeyConstraint("code", name=op.f("pk_currencies")),
        sa.CheckConstraint("code ~ '^[a-z][a-z0-9_]{1,15}$'", name=op.f("ck_currencies_code_format")),
    )

    op.create_table(
        "wallets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("player_id", sa.Uuid(), nullable=False),
        sa.Column("currency_code", sa.String(16), nullable=False),
        sa.Column("balance", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("version", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_wallets")),
        sa.ForeignKeyConstraint(
            ["player_id"], ["players.id"], ondelete="RESTRICT",
            name=op.f("fk_wallets_player_id_players"),
        ),
        sa.ForeignKeyConstraint(
            ["currency_code"], ["currencies.code"], ondelete="RESTRICT",
            name=op.f("fk_wallets_currency_code_currencies"),
        ),
        sa.UniqueConstraint("player_id", "currency_code", name="uq_wallets_player_currency"),
        sa.UniqueConstraint("id", "currency_code", name="uq_wallets_id_currency"),
        sa.CheckConstraint("balance BETWEEN 0 AND 1000000000000", name=op.f("ck_wallets_balance_range")),
        sa.CheckConstraint("version >= 0", name=op.f("ck_wallets_version_nonnegative")),
    )

    op.create_table(
        "economy_transactions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("idempotency_key", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("currency_code", sa.String(16), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("source_wallet_id", sa.Uuid(), nullable=True),
        sa.Column("target_wallet_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_economy_transactions")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_economy_transactions_idempotency_key")),
        sa.UniqueConstraint("id", "currency_code", name="uq_economy_tx_id_currency"),
        sa.ForeignKeyConstraint(
            ["currency_code"], ["currencies.code"], ondelete="RESTRICT",
            name=op.f("fk_economy_transactions_currency_code_currencies"),
        ),
        sa.ForeignKeyConstraint(
            ["source_wallet_id", "currency_code"], ["wallets.id", "wallets.currency_code"],
            ondelete="RESTRICT", name="fk_economy_tx_source_currency",
        ),
        sa.ForeignKeyConstraint(
            ["target_wallet_id", "currency_code"], ["wallets.id", "wallets.currency_code"],
            ondelete="RESTRICT", name="fk_economy_tx_target_currency",
        ),
        sa.CheckConstraint("amount BETWEEN 1 AND 1000000000000", name=op.f("ck_economy_transactions_amount_range")),
        sa.CheckConstraint(
            "(kind = 'credit' AND source_wallet_id IS NULL AND target_wallet_id IS NOT NULL)"
            " OR (kind = 'debit' AND source_wallet_id IS NOT NULL AND target_wallet_id IS NULL)"
            " OR (kind = 'transfer' AND source_wallet_id IS NOT NULL"
            " AND target_wallet_id IS NOT NULL AND source_wallet_id <> target_wallet_id)",
            name=op.f("ck_economy_transactions_operation_shape"),
        ),
    )
    op.create_index(
        op.f("ix_economy_transactions_currency_code"), "economy_transactions", ["currency_code"],
    )

    op.create_table(
        "ledger_entries",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("transaction_id", sa.Uuid(), nullable=False),
        sa.Column("wallet_id", sa.Uuid(), nullable=False),
        sa.Column("wallet_version", sa.BigInteger(), nullable=False),
        sa.Column("currency_code", sa.String(16), nullable=False),
        sa.Column("delta", sa.BigInteger(), nullable=False),
        sa.Column("balance_after", sa.BigInteger(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ledger_entries")),
        sa.UniqueConstraint("transaction_id", "wallet_id", name="uq_ledger_tx_wallet"),
        sa.UniqueConstraint("wallet_id", "wallet_version", name="uq_ledger_wallet_version"),
        sa.ForeignKeyConstraint(
            ["transaction_id", "currency_code"],
            ["economy_transactions.id", "economy_transactions.currency_code"],
            ondelete="RESTRICT", name="fk_ledger_tx_currency",
        ),
        sa.ForeignKeyConstraint(
            ["wallet_id", "currency_code"], ["wallets.id", "wallets.currency_code"],
            ondelete="RESTRICT", name="fk_ledger_wallet_currency",
        ),
        sa.CheckConstraint("wallet_version > 0", name=op.f("ck_ledger_entries_version_positive")),
        sa.CheckConstraint(
            "delta BETWEEN -1000000000000 AND 1000000000000 AND delta <> 0",
            name=op.f("ck_ledger_entries_delta_range"),
        ),
        sa.CheckConstraint(
            "balance_after BETWEEN 0 AND 1000000000000",
            name=op.f("ck_ledger_entries_balance_after_range"),
        ),
    )


def downgrade():
    op.drop_table("ledger_entries")
    op.drop_index(op.f("ix_economy_transactions_currency_code"), table_name="economy_transactions")
    op.drop_table("economy_transactions")
    op.drop_table("wallets")
    op.drop_table("currencies")
