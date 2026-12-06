"""Durable domain event outbox and delivery state."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0006_domain_events"
down_revision = "0005_background_workers"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "outbox_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("schema_version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("aggregate_type", sa.String(40), nullable=False),
        sa.Column("aggregate_id", sa.Uuid(), nullable=False),
        sa.Column("player_ids", postgresql.JSONB(), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=True),
        sa.Column("lease_token", sa.Uuid(), nullable=True),
        sa.Column("attempt_count", sa.BigInteger(), server_default=sa.text("0"), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(64), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_outbox_events")),
        sa.CheckConstraint("schema_version = 1", name=op.f("ck_outbox_events_schema_version")),
        sa.CheckConstraint("jsonb_typeof(player_ids) = 'array'", name=op.f("ck_outbox_events_players_array")),
        sa.CheckConstraint("jsonb_typeof(payload) = 'object'", name=op.f("ck_outbox_events_payload_object")),
        sa.CheckConstraint("attempt_count >= 0", name=op.f("ck_outbox_events_attempt_nonnegative")),
        sa.CheckConstraint(
            "(published_at IS NULL AND next_attempt_at IS NOT NULL)"
            " OR (published_at IS NOT NULL AND next_attempt_at IS NULL AND lease_token IS NULL)",
            name=op.f("ck_outbox_events_delivery_shape"),
        ),
    )
    op.create_index("ix_outbox_events_due", "outbox_events", ["next_attempt_at", "id"], postgresql_where=sa.text("published_at IS NULL"))
    op.create_index("ix_outbox_events_history", "outbox_events", ["occurred_at", "id"])
    op.create_index("ix_outbox_events_player_ids", "outbox_events", ["player_ids"], postgresql_using="gin")


def downgrade():
    # Stop API/worker/beat first. Downgrade discards domain event history.
    for index in ("ix_outbox_events_player_ids", "ix_outbox_events_history", "ix_outbox_events_due"):
        op.drop_index(index, table_name="outbox_events")
    op.drop_table("outbox_events")
