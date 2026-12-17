"""Setup and cleanup tests, logins, test mailboxes, and questions that a run asks a person."""
import sqlalchemy as sa
from alembic import op

revision = "012"
down_revision = "011"

ID = sa.String(36)
TIME = sa.DateTime(timezone=True)


def upgrade():
    for table in ("environments", "test_suites", "test_cases"):
        op.add_column(table, sa.Column("hooks", sa.JSON(), nullable=False, server_default="{}"))
    op.add_column("environments", sa.Column(
        "inbox", sa.JSON(), nullable=False, server_default="{}"))
    op.add_column("environments", sa.Column(
        "logins", sa.JSON(), nullable=False, server_default="[]"))
    op.create_table(
        "run_inputs",
        sa.Column("id", ID, primary_key=True),
        sa.Column("run_id", ID, sa.ForeignKey("runs.id"), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("value", sa.Text()),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("expires_at", TIME, nullable=False),
        sa.Column("created_at", TIME, nullable=False),
    )
    op.create_index("ix_run_inputs_run_id", "run_inputs", ["run_id"])


def downgrade():
    op.drop_table("run_inputs")
    for column in ("logins", "inbox"):
        op.drop_column("environments", column)
    for table in ("environments", "test_suites", "test_cases"):
        op.drop_column(table, "hooks")
