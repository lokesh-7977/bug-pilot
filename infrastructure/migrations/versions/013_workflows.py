"""Workflows of a run with their value tables, and events that can be stored only once."""
import sqlalchemy as sa
from alembic import op

revision = "013"
down_revision = "012"

ID = sa.String(36)
TIME = sa.DateTime(timezone=True)


def upgrade():
    op.add_column("events", sa.Column("key", sa.String(120)))
    op.create_unique_constraint("uq_events_key", "events", ["key"])
    op.create_table(
        "workflows",
        sa.Column("id", ID, primary_key=True),
        sa.Column("run_id", ID, sa.ForeignKey("runs.id"), nullable=False),
        sa.Column("project_id", ID, sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("key", sa.String(40), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("page_url", sa.String(2000), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.Column("created_at", TIME, nullable=False),
        sa.Column("started_at", TIME),
        sa.Column("finished_at", TIME),
        sa.UniqueConstraint("run_id", "key"),
    )
    op.create_index("ix_workflows_run_id", "workflows", ["run_id"])
    op.create_index("ix_workflows_project_id", "workflows", ["project_id"])
    # The rule that a run works on one workflow at a time, kept by the database as well.
    op.create_index("uq_workflows_running", "workflows", ["run_id"], unique=True,
                    postgresql_where=sa.text("status = 'running'"),
                    sqlite_where=sa.text("status = 'running'"))
    op.create_table(
        "workflow_cases",
        sa.Column("id", ID, primary_key=True),
        sa.Column("run_id", ID, sa.ForeignKey("runs.id"), nullable=False),
        sa.Column("workflow_id", ID, sa.ForeignKey("workflows.id"), nullable=False),
        sa.Column("key", sa.String(200), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("field", sa.Text(), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("category", sa.String(20), nullable=False),
        sa.Column("expected", sa.Text(), nullable=False),
        sa.Column("actual", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=False),
        sa.Column("data", sa.JSON(), nullable=False),
        sa.UniqueConstraint("workflow_id", "key"),
    )
    op.create_index("ix_workflow_cases_run_id", "workflow_cases", ["run_id"])


def downgrade():
    op.drop_table("workflow_cases")
    op.drop_table("workflows")
    op.drop_constraint("uq_events_key", "events", type_="unique")
    op.drop_column("events", "key")
