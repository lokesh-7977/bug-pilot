"""What lists show about a run, stored beside its report, so that a list reads no whole reports."""
import sqlalchemy as sa
from alembic import op

revision = "020"
down_revision = "019"

runs = sa.table("runs", sa.column("id"), sa.column("report", sa.JSON), sa.column("summary", sa.JSON))
PLAIN = ("tests", "environment", "provider", "error", "stop", "elapsed_seconds", "tools", "model_calls",
         "estimated_cost_usd")
FINDING = ("id", "title", "severity", "status", "confidence", "category", "page_url")


def short(report: dict) -> dict:
    scenarios: dict[str, int] = {}
    for item in report.get("scenario_results") or []:
        status = item.get("status", "unknown")
        scenarios[status] = scenarios.get(status, 0) + 1
    return {
        **{key: report[key] for key in PLAIN if key in report},
        "datasets": len(report.get("datasets") or []), "scenarios": scenarios,
        "findings": [{key: item.get(key, "") for key in FINDING}
                     for item in report.get("findings") or []]}


def upgrade():
    op.add_column("runs", sa.Column("summary", sa.JSON(), nullable=False, server_default="{}"))
    connection = op.get_bind()
    for run_id in connection.scalars(sa.select(runs.c.id)).all():
        report = connection.scalar(sa.select(runs.c.report).where(runs.c.id == run_id))
        connection.execute(runs.update().where(runs.c.id == run_id).values(summary=short(report or {})))


def downgrade():
    op.drop_column("runs", "summary")
