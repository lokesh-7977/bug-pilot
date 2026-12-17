"""Persist immutable external-action proposals and their outcomes."""
import sqlalchemy as sa
from alembic import op

revision = "003"
down_revision = "002"


def upgrade():
    op.create_table("approvals",
                    sa.Column("id", sa.String(36), primary_key=True),
                    sa.Column("run_id", sa.String(36), sa.ForeignKey("runs.id"), nullable=False),
                    sa.Column("finding_id", sa.String(100), nullable=False),
                    sa.Column("repository", sa.String(200), nullable=False),
                    sa.Column("payload", sa.JSON(), nullable=False),
                    sa.Column("digest", sa.String(64), nullable=False),
                    sa.Column("status", sa.String(20), nullable=False),
                    sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
                    sa.Column("result", sa.JSON(), nullable=False),
                    sa.UniqueConstraint("run_id", "finding_id", "repository"))
    op.create_index("ix_approvals_run_id", "approvals", ["run_id"])


def downgrade():
    op.drop_table("approvals")
