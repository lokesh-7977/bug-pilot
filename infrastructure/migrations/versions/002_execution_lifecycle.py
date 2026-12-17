"""Transactional dispatch outbox and fenced worker leases."""

import sqlalchemy as sa
from alembic import op

revision = "002"
down_revision = "001"


def upgrade():
    op.add_column("runs", sa.Column("generation", sa.Integer(), server_default="0", nullable=False))
    op.add_column("runs", sa.Column("lease_owner", sa.String(36), nullable=True))
    op.add_column("runs", sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        "dispatches",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("runs.id"), nullable=False),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_error", sa.String(100), nullable=True),
        sa.UniqueConstraint("run_id", "generation"),
    )
    op.create_index("ix_dispatches_run_id", "dispatches", ["run_id"])


def downgrade():
    op.drop_table("dispatches")
    for name in ("lease_until", "lease_owner", "generation"):
        op.drop_column("runs", name)
