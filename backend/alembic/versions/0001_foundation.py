"""Create players, catalog and inventory tables."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0001_foundation"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "players",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("username", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_players")),
        sa.UniqueConstraint("username", name=op.f("uq_players_username")),
        sa.CheckConstraint("username ~ '^[a-z0-9_]{3,32}$'", name=op.f("ck_players_username_format")),
    )

    op.create_table(
        "item_templates",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("rarity", sa.String(16), nullable=False),
        sa.Column("max_stack", sa.Integer(), nullable=False),
        sa.Column("attributes", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_item_templates")),
        sa.UniqueConstraint("code", name=op.f("uq_item_templates_code")),
        sa.CheckConstraint("rarity IN ('common', 'rare', 'epic', 'legendary')", name=op.f("ck_item_templates_rarity")),
        sa.CheckConstraint("max_stack BETWEEN 1 AND 100000", name=op.f("ck_item_templates_max_stack_range")),
        sa.CheckConstraint("jsonb_typeof(attributes) = 'object'", name=op.f("ck_item_templates_attributes_object")),
    )

    op.create_table(
        "inventories",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("player_id", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("capacity", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inventories")),
        sa.ForeignKeyConstraint(["player_id"], ["players.id"], ondelete="RESTRICT", name=op.f("fk_inventories_player_id_players")),
        sa.UniqueConstraint("player_id", "kind", name="uq_inventories_player_kind"),
        sa.CheckConstraint("kind IN ('bag', 'warehouse')", name=op.f("ck_inventories_kind")),
        sa.CheckConstraint("capacity BETWEEN 1 AND 500", name=op.f("ck_inventories_capacity_range")),
    )

    op.create_table(
        "inventory_stacks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("inventory_id", sa.Uuid(), nullable=False),
        sa.Column("item_template_id", sa.Uuid(), nullable=False),
        sa.Column("slot_index", sa.Integer(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inventory_stacks")),
        sa.ForeignKeyConstraint(["inventory_id"], ["inventories.id"], ondelete="RESTRICT", name=op.f("fk_inventory_stacks_inventory_id_inventories")),
        sa.ForeignKeyConstraint(["item_template_id"], ["item_templates.id"], ondelete="RESTRICT", name=op.f("fk_inventory_stacks_item_template_id_item_templates")),
        sa.UniqueConstraint("inventory_id", "slot_index", name="uq_inventory_stacks_slot"),
        sa.CheckConstraint("slot_index >= 0", name=op.f("ck_inventory_stacks_slot_nonnegative")),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_inventory_stacks_quantity_positive")),
    )
    op.create_index(op.f("ix_inventory_stacks_item_template_id"), "inventory_stacks", ["item_template_id"])


def downgrade():
    op.drop_index(op.f("ix_inventory_stacks_item_template_id"), table_name="inventory_stacks")
    op.drop_table("inventory_stacks")
    op.drop_table("inventories")
    op.drop_table("item_templates")
    op.drop_table("players")
