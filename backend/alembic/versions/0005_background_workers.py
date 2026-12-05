"""Add durable crafting dispatch leases and retries."""

from alembic import op
import sqlalchemy as sa

revision = "0005_background_workers"
down_revision = "0004_crafting"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("crafting_jobs", sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("crafting_jobs", sa.Column("dispatch_token", sa.Uuid(), nullable=True))
    op.add_column("crafting_jobs", sa.Column("auto_attempts", sa.BigInteger(), server_default=sa.text("0"), nullable=False))
    op.add_column("crafting_jobs", sa.Column("last_auto_error", sa.String(64), nullable=True))
    # Existing pending jobs must enter the scheduler, finished jobs must not.
    op.execute("UPDATE crafting_jobs SET next_attempt_at = ready_at WHERE status = 'pending'")
    op.create_check_constraint(op.f("ck_crafting_jobs_auto_attempts_nonnegative"), "crafting_jobs", "auto_attempts >= 0")
    op.create_check_constraint(
        op.f("ck_crafting_jobs_dispatch_shape"), "crafting_jobs",
        "(status = 'pending' AND next_attempt_at IS NOT NULL AND next_attempt_at >= ready_at)"
        " OR (status IN ('completed', 'cancelled') AND next_attempt_at IS NULL AND dispatch_token IS NULL)",
    )
    op.create_index("ix_crafting_jobs_dispatch_due", "crafting_jobs", ["status", "next_attempt_at", "id"])


def downgrade():
    # Stop workers first. Domain state and all reserved ingredients stay intact.
    op.drop_index("ix_crafting_jobs_dispatch_due", table_name="crafting_jobs")
    op.drop_constraint(op.f("ck_crafting_jobs_dispatch_shape"), "crafting_jobs", type_="check")
    op.drop_constraint(op.f("ck_crafting_jobs_auto_attempts_nonnegative"), "crafting_jobs", type_="check")
    for col in ("last_auto_error", "auto_attempts", "dispatch_token", "next_attempt_at"):
        op.drop_column("crafting_jobs", col)
