"""Create reserved market listings, purchases and idempotent commands."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0003_marketplace"
down_revision = "0002_economy"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "market_listings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("seller_player_id", sa.Uuid(), nullable=False),
        sa.Column("seller_wallet_id", sa.Uuid(), nullable=False),
        sa.Column("source_inventory_id", sa.Uuid(), nullable=False),
        sa.Column("item_template_id", sa.Uuid(), nullable=False),
        sa.Column("currency_code", sa.String(16), nullable=False),
        sa.Column("initial_quantity", sa.Integer(), nullable=False),
        sa.Column("remaining_quantity", sa.Integer(), nullable=False),
        sa.Column("price_per_unit", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_market_listings")),
        sa.UniqueConstraint("id", "currency_code", name="uq_market_listing_id_currency"),
        sa.ForeignKeyConstraint(
            ["seller_player_id"], ["players.id"], ondelete="RESTRICT",
            name=op.f("fk_market_listings_seller_player_id_players"),
        ),
        sa.ForeignKeyConstraint(
            ["source_inventory_id"], ["inventories.id"], ondelete="RESTRICT",
            name=op.f("fk_market_listings_source_inventory_id_inventories"),
        ),
        sa.ForeignKeyConstraint(
            ["item_template_id"], ["item_templates.id"], ondelete="RESTRICT",
            name=op.f("fk_market_listings_item_template_id_item_templates"),
        ),
        sa.ForeignKeyConstraint(
            ["seller_wallet_id", "currency_code"], ["wallets.id", "wallets.currency_code"],
            ondelete="RESTRICT", name="fk_market_listing_wallet_currency",
        ),
        sa.CheckConstraint("initial_quantity BETWEEN 1 AND 100000", name=op.f("ck_market_listings_initial_quantity_range")),
        sa.CheckConstraint("remaining_quantity BETWEEN 0 AND initial_quantity", name=op.f("ck_market_listings_remaining_quantity_range")),
        sa.CheckConstraint("price_per_unit BETWEEN 1 AND 1000000000000", name=op.f("ck_market_listings_unit_price_range")),
        sa.CheckConstraint("initial_quantity * price_per_unit <= 1000000000000", name=op.f("ck_market_listings_total_price_limit")),
        sa.CheckConstraint(
            "(status = 'active' AND remaining_quantity > 0)"
            " OR (status IN ('sold', 'cancelled') AND remaining_quantity = 0)",
            name=op.f("ck_market_listings_status_shape"),
        ),
    )
    for column in ("seller_player_id", "item_template_id", "status"):
        op.create_index(op.f(f"ix_market_listings_{column}"), "market_listings", [column])

    op.create_table(
        "market_purchases",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("listing_id", sa.Uuid(), nullable=False),
        sa.Column("buyer_player_id", sa.Uuid(), nullable=False),
        sa.Column("buyer_inventory_id", sa.Uuid(), nullable=False),
        sa.Column("buyer_wallet_id", sa.Uuid(), nullable=False),
        sa.Column("currency_code", sa.String(16), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("price_per_unit", sa.BigInteger(), nullable=False),
        sa.Column("total_price", sa.BigInteger(), nullable=False),
        sa.Column("economy_transaction_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_market_purchases")),
        sa.UniqueConstraint("economy_transaction_id", name=op.f("uq_market_purchases_economy_transaction_id")),
        sa.ForeignKeyConstraint(
            ["buyer_player_id"], ["players.id"], ondelete="RESTRICT",
            name=op.f("fk_market_purchases_buyer_player_id_players"),
        ),
        sa.ForeignKeyConstraint(
            ["buyer_inventory_id"], ["inventories.id"], ondelete="RESTRICT",
            name=op.f("fk_market_purchases_buyer_inventory_id_inventories"),
        ),
        sa.ForeignKeyConstraint(
            ["listing_id", "currency_code"], ["market_listings.id", "market_listings.currency_code"],
            ondelete="RESTRICT", name="fk_market_purchase_listing_currency",
        ),
        sa.ForeignKeyConstraint(
            ["buyer_wallet_id", "currency_code"], ["wallets.id", "wallets.currency_code"],
            ondelete="RESTRICT", name="fk_market_purchase_wallet_currency",
        ),
        sa.ForeignKeyConstraint(
            ["economy_transaction_id", "currency_code"], ["economy_transactions.id", "economy_transactions.currency_code"],
            ondelete="RESTRICT", name="fk_market_purchase_tx_currency",
        ),
        sa.CheckConstraint("quantity BETWEEN 1 AND 100000", name=op.f("ck_market_purchases_quantity_range")),
        sa.CheckConstraint("price_per_unit BETWEEN 1 AND 1000000000000", name=op.f("ck_market_purchases_unit_price_range")),
        sa.CheckConstraint(
            "total_price BETWEEN 1 AND 1000000000000 AND total_price = quantity * price_per_unit",
            name=op.f("ck_market_purchases_total_price"),
        ),
    )
    for column in ("listing_id", "buyer_player_id"):
        op.create_index(op.f(f"ix_market_purchases_{column}"), "market_purchases", [column])

    op.create_table(
        "market_commands",
        sa.Column("idempotency_key", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("request_data", postgresql.JSONB(), nullable=False),
        sa.Column("response_data", postgresql.JSONB(none_as_null=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("idempotency_key", name=op.f("pk_market_commands")),
        sa.CheckConstraint("kind IN ('list', 'buy', 'cancel')", name=op.f("ck_market_commands_kind")),
        sa.CheckConstraint("jsonb_typeof(request_data) = 'object'", name=op.f("ck_market_commands_request_object")),
        sa.CheckConstraint(
            "response_data IS NULL OR jsonb_typeof(response_data) = 'object'",
            name=op.f("ck_market_commands_response_object"),
        ),
    )


def downgrade():
    # Refuse to silently delete items still held in market reservations.
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM market_listings WHERE remaining_quantity > 0
            ) THEN
                RAISE EXCEPTION 'Cannot downgrade: active marketplace reservations exist';
            END IF;
        END;
        $$;
    """)
    op.drop_table("market_commands")
    for column in ("listing_id", "buyer_player_id"):
        op.drop_index(op.f(f"ix_market_purchases_{column}"), table_name="market_purchases")
    op.drop_table("market_purchases")
    for column in ("seller_player_id", "item_template_id", "status"):
        op.drop_index(op.f(f"ix_market_listings_{column}"), table_name="market_listings")
    op.drop_table("market_listings")
