"""Create immutable crafting recipes, durable jobs, and idempotent commands."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "0004_crafting"
down_revision = "0003_marketplace"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "recipes",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("duration_seconds", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recipes")),
        sa.UniqueConstraint("code", name=op.f("uq_recipes_code")),
        sa.CheckConstraint("code ~ '^[a-z0-9_]{2,64}$'", name=op.f("ck_recipes_code_format")),
        sa.CheckConstraint("duration_seconds BETWEEN 1 AND 3600", name=op.f("ck_recipes_duration_range")),
    )
    for table in ("recipe_inputs", "recipe_outputs"):
        op.create_table(
            table,
            sa.Column("recipe_id", sa.Uuid(), nullable=False),
            sa.Column("item_template_id", sa.Uuid(), nullable=False),
            sa.Column("quantity", sa.Integer(), nullable=False),
            sa.PrimaryKeyConstraint("recipe_id", "item_template_id", name=op.f(f"pk_{table}")),
            sa.ForeignKeyConstraint(["recipe_id"], ["recipes.id"], ondelete="RESTRICT", name=op.f(f"fk_{table}_recipe_id_recipes")),
            sa.ForeignKeyConstraint(["item_template_id"], ["item_templates.id"], ondelete="RESTRICT", name=op.f(f"fk_{table}_item_template_id_item_templates")),
            sa.CheckConstraint("quantity BETWEEN 1 AND 100000", name=op.f(f"ck_{table}_quantity_range")),
        )
    op.create_table(
        "crafting_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("player_id", sa.Uuid(), nullable=False),
        sa.Column("recipe_id", sa.Uuid(), nullable=False),
        sa.Column("source_inventory_id", sa.Uuid(), nullable=False),
        sa.Column("output_inventory_id", sa.Uuid(), nullable=False),
        sa.Column("settled_inventory_id", sa.Uuid(), nullable=True),
        sa.Column("batch_size", sa.Integer(), nullable=False),
        sa.Column("duration_seconds", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ready_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_crafting_jobs")),
        sa.ForeignKeyConstraint(["player_id"], ["players.id"], ondelete="RESTRICT", name=op.f("fk_crafting_jobs_player_id_players")),
        sa.ForeignKeyConstraint(["recipe_id"], ["recipes.id"], ondelete="RESTRICT", name=op.f("fk_crafting_jobs_recipe_id_recipes")),
        sa.ForeignKeyConstraint(["source_inventory_id"], ["inventories.id"], ondelete="RESTRICT", name=op.f("fk_crafting_jobs_source_inventory_id_inventories")),
        sa.ForeignKeyConstraint(["output_inventory_id"], ["inventories.id"], ondelete="RESTRICT", name=op.f("fk_crafting_jobs_output_inventory_id_inventories")),
        sa.ForeignKeyConstraint(["settled_inventory_id"], ["inventories.id"], ondelete="RESTRICT", name=op.f("fk_crafting_jobs_settled_inventory_id_inventories")),
        sa.CheckConstraint("batch_size BETWEEN 1 AND 100", name=op.f("ck_crafting_jobs_batch_range")),
        sa.CheckConstraint("duration_seconds BETWEEN 1 AND 86400", name=op.f("ck_crafting_jobs_duration_range")),
        sa.CheckConstraint("ready_at = started_at + duration_seconds * INTERVAL '1 second'", name=op.f("ck_crafting_jobs_ready_time")),
        sa.CheckConstraint(
            "(status = 'pending' AND finished_at IS NULL AND settled_inventory_id IS NULL)"
            " OR (status IN ('completed', 'cancelled') AND finished_at IS NOT NULL"
            " AND settled_inventory_id IS NOT NULL AND finished_at >= started_at)",
            name=op.f("ck_crafting_jobs_status_shape"),
        ),
        sa.CheckConstraint("status <> 'completed' OR finished_at >= ready_at", name=op.f("ck_crafting_jobs_completed_ready")),
    )
    for col in ("player_id", "recipe_id"):
        op.create_index(op.f(f"ix_crafting_jobs_{col}"), "crafting_jobs", [col])
    op.create_index("ix_crafting_jobs_status_ready_at", "crafting_jobs", ["status", "ready_at", "id"])
    op.create_table(
        "crafting_commands",
        sa.Column("idempotency_key", sa.Uuid(), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("request_data", postgresql.JSONB(), nullable=False),
        sa.Column("response_data", postgresql.JSONB(none_as_null=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("idempotency_key", name=op.f("pk_crafting_commands")),
        sa.CheckConstraint("kind IN ('start', 'complete', 'cancel')", name=op.f("ck_crafting_commands_kind")),
        sa.CheckConstraint("jsonb_typeof(request_data) = 'object'", name=op.f("ck_crafting_commands_request_object")),
        sa.CheckConstraint("response_data IS NULL OR jsonb_typeof(response_data) = 'object'", name=op.f("ck_crafting_commands_response_object")),
    )


def downgrade():
    # Stop API/workers before downgrade. The lock also prevents a new reservation
    # from committing between the guard and DROP TABLE.
    op.execute("LOCK TABLE crafting_jobs IN ACCESS EXCLUSIVE MODE")
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM crafting_jobs WHERE status = 'pending') THEN
                RAISE EXCEPTION 'Cannot downgrade: pending crafting jobs exist';
            END IF;
        END;
        $$;
    """)
    op.drop_table("crafting_commands")
    op.drop_index("ix_crafting_jobs_status_ready_at", table_name="crafting_jobs")
    for col in ("player_id", "recipe_id"):
        op.drop_index(op.f(f"ix_crafting_jobs_{col}"), table_name="crafting_jobs")
    op.drop_table("crafting_jobs")
    op.drop_table("recipe_outputs")
    op.drop_table("recipe_inputs")
    op.drop_table("recipes")
