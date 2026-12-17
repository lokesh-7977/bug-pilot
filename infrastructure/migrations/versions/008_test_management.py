"""Persistent findings, saved tests, suites, environments and API contracts."""
import sqlalchemy as sa
from alembic import op

revision = "008"
down_revision = "007"

ID = sa.String(36)
TIME = sa.DateTime(timezone=True)


def key(name="id"):
    return sa.Column(name, ID, primary_key=True)


def ref(name, target, nullable=False, **extra):
    return sa.Column(name, ID, sa.ForeignKey(f"{target}.id"), nullable=nullable, **extra)


def text(name, size, default=None):
    return sa.Column(name, sa.String(size), nullable=False, server_default=default)


def data(name, default="{}"):
    return sa.Column(name, sa.JSON(), nullable=False, server_default=default)


def number(name, default=None):
    return sa.Column(name, sa.Integer(), nullable=False, server_default=default)


def time(name="created_at"):
    return sa.Column(name, TIME, nullable=False)


INDEXES = [
    ("environments", "project_id"), ("findings", "project_id"), ("findings", "status"),
    ("findings", "last_seen"), ("finding_events", "finding_id"), ("test_cases", "project_id"),
    ("test_cases", "status"), ("test_cases", "finding_id"), ("test_case_versions", "case_id"),
    ("test_suites", "project_id"), ("test_suite_cases", "case_id"), ("test_executions", "run_id"),
    ("test_executions", "case_id"), ("test_executions", "created_at"),
    ("healing_events", "case_id"), ("healing_events", "run_id"), ("api_contracts", "project_id"),
]
TABLES = ["api_contracts", "healing_events", "test_executions", "test_suite_cases", "test_suites",
          "test_case_versions", "test_cases", "finding_events", "findings", "environments"]


def upgrade():
    op.create_table(
        "environments", key(), ref("project_id", "projects"), text("name", 60), text("kind", 20),
        text("base_url", 2048), sa.Column("api_url", sa.String(2048)), data("variables"),
        sa.Column("secrets", sa.Text()), data("secret_names", "[]"),
        sa.Column("allow_writes", sa.Boolean(), nullable=False), time(),
        sa.UniqueConstraint("project_id", "name"),
    )
    op.create_table(
        "findings", key(), ref("project_id", "projects"), text("fingerprint", 100),
        text("title", 300), text("category", 40), text("severity", 20), text("status", 20),
        text("basis", 20), text("first_run_id", 36), text("last_run_id", 36),
        number("occurrences"), data("data"), time("first_seen"), time("last_seen"),
        sa.UniqueConstraint("project_id", "fingerprint"),
    )
    op.create_table(
        "finding_events", sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        ref("finding_id", "findings"), sa.Column("run_id", ID), text("actor", 100),
        text("status", 20), text("note", 500, ""), time(),
    )
    op.create_table(
        "test_cases", key(), ref("project_id", "projects"), text("title", 200),
        text("description", 2000, ""), text("kind", 20), text("feature", 120, ""),
        text("priority", 10), text("risk", 20), data("tags", "[]"), data("requirements", "[]"),
        data("spec"), number("version"), text("status", 20), text("status_reason", 500, ""),
        text("origin", 20), text("origin_ref", 200, ""),
        ref("finding_id", "findings", nullable=True), time(), time("updated_at"),
    )
    op.create_table(
        "test_case_versions", key(), ref("case_id", "test_cases"), number("version"), data("spec"),
        text("note", 500, ""), text("actor", 100), time(),
        sa.UniqueConstraint("case_id", "version"),
    )
    op.create_table(
        "test_suites", key(), ref("project_id", "projects"), text("name", 100),
        text("category", 20), text("description", 1000, ""), time(),
        sa.UniqueConstraint("project_id", "name"),
    )
    op.create_table(
        "test_suite_cases", ref("suite_id", "test_suites", primary_key=True),
        ref("case_id", "test_cases", primary_key=True), number("position", "0"),
    )
    op.create_table(
        "test_executions", key(), ref("run_id", "runs"), ref("case_id", "test_cases"),
        number("case_version"), text("status", 20),
        sa.Column("flaky", sa.Boolean(), nullable=False), number("duration_ms"), data("detail"),
        time(), sa.UniqueConstraint("run_id", "case_id"),
    )
    op.create_table(
        "healing_events", key(), ref("case_id", "test_cases"), number("case_version"),
        ref("run_id", "runs"), number("step"), data("before"), data("after"), text("reason", 500),
        number("score"), text("status", 20), sa.Column("decided_by", sa.String(100)), time(),
    )
    op.create_table(
        "api_contracts", key(), ref("project_id", "projects"), text("name", 100),
        number("version"), text("content_hash", 64), data("document"), data("changes", "[]"),
        time(), sa.UniqueConstraint("project_id", "name", "version"),
    )
    for table, column in INDEXES:
        op.create_index(f"ix_{table}_{column}", table, [column])


def downgrade():
    for table in TABLES:
        op.drop_table(table)
