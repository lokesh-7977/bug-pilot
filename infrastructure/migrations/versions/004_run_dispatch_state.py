"""Persist execution state and bounded worker recovery metadata."""
import sqlalchemy as sa
from alembic import op

revision = "004"
down_revision = "003"


def upgrade():
    op.add_column("runs", sa.Column("resume_state", sa.JSON(), nullable=True))
    op.add_column(
        "runs", sa.Column("consecutive_failures", sa.Integer(), server_default="0", nullable=False)
    )
    op.add_column(
        "runs", sa.Column("max_runtime_seconds", sa.Integer(), server_default="180", nullable=False)
    )
    op.add_column("runs", sa.Column("last_heartbeat", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_dispatches_status_available_at", "dispatches", ["status", "available_at"])


def downgrade():
    op.drop_index("ix_dispatches_status_available_at", table_name="dispatches")
    for name in ("last_heartbeat", "max_runtime_seconds", "consecutive_failures", "resume_state"):
        op.drop_column("runs", name)
