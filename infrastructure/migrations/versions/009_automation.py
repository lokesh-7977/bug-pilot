"""Schedules and notifications."""
import sqlalchemy as sa
from alembic import op

revision = "009"
down_revision = "008"

ID = sa.String(36)
TIME = sa.DateTime(timezone=True)
INDEXES = [
    ("schedules", "project_id"), ("schedules", "next_run_at"),
    ("notification_channels", "project_id"), ("notification_deliveries", "channel_id"),
    ("notification_deliveries", "available_at"),
]


def upgrade():
    op.create_table(
        "schedules",
        sa.Column("id", ID, primary_key=True),
        sa.Column("project_id", ID, sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("cron", sa.String(100), nullable=False),
        sa.Column("timezone", sa.String(60), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("suite_id", ID, sa.ForeignKey("test_suites.id")),
        sa.Column("environment_id", ID, sa.ForeignKey("environments.id")),
        sa.Column("allow_writes", sa.Boolean(), nullable=False),
        sa.Column("concurrency", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("next_run_at", TIME, nullable=False),
        sa.Column("checked_at", TIME),
        sa.Column("last_run_id", ID),
        sa.Column("note", sa.String(500), nullable=False),
        sa.Column("created_at", TIME, nullable=False),
        sa.UniqueConstraint("project_id", "name"),
    )
    op.create_table(
        "notification_channels",
        sa.Column("id", ID, primary_key=True),
        sa.Column("project_id", ID, sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("target", sa.Text(), nullable=False),
        sa.Column("host", sa.String(255), nullable=False),
        sa.Column("signed", sa.Boolean(), nullable=False),
        sa.Column("when", sa.String(20), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("created_at", TIME, nullable=False),
        sa.UniqueConstraint("project_id", "name"),
    )
    op.create_table(
        "notification_deliveries",
        sa.Column("id", ID, primary_key=True),
        sa.Column("channel_id", ID, sa.ForeignKey("notification_channels.id"), nullable=False),
        sa.Column("run_id", ID),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("available_at", TIME, nullable=False),
        sa.Column("last_error", sa.String(300)),
        sa.Column("created_at", TIME, nullable=False),
    )
    for table, column in INDEXES:
        op.create_index(f"ix_{table}_{column}", table, [column])


def downgrade():
    for table in ("notification_deliveries", "notification_channels", "schedules"):
        op.drop_table(table)
