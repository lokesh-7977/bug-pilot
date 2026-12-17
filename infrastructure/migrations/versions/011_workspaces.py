"""Workspaces with members, invitations and limits, and an audit log that can be filtered."""
import sqlalchemy as sa
from alembic import op

revision = "011"
down_revision = "010"

ID = sa.String(36)
TIME = sa.DateTime(timezone=True)


def upgrade():
    op.create_table(
        "workspaces",
        sa.Column("id", ID, primary_key=True),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("max_active_runs", sa.Integer(), nullable=False),
        sa.Column("monthly_ai_usd", sa.Float()),
        sa.Column("created_at", TIME, nullable=False),
    )
    op.create_table(
        "memberships",
        sa.Column("workspace_id", ID, sa.ForeignKey("workspaces.id"), primary_key=True),
        sa.Column("user_id", ID, sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("created_at", TIME, nullable=False),
    )
    op.create_index("ix_memberships_user_id", "memberships", ["user_id"])
    op.create_table(
        "invitations",
        sa.Column("id", ID, primary_key=True),
        sa.Column("workspace_id", ID, sa.ForeignKey("workspaces.id"), nullable=False),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("note", sa.String(200), nullable=False),
        sa.Column("code_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("invited_by", ID, nullable=False),
        sa.Column("expires_at", TIME, nullable=False),
        sa.Column("accepted_by", ID),
        sa.Column("created_at", TIME, nullable=False),
    )
    op.create_index("ix_invitations_workspace_id", "invitations", ["workspace_id"])
    op.create_table(
        "ai_usage",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("project_id", ID, nullable=False),
        sa.Column("workspace_id", ID),
        sa.Column("cost_usd", sa.Float(), nullable=False),
        sa.Column("created_at", TIME, nullable=False),
    )
    op.create_index("ix_ai_usage_workspace_id", "ai_usage", ["workspace_id"])
    op.add_column("projects", sa.Column("workspace_id", ID))
    op.create_foreign_key("fk_projects_workspace", "projects", "workspaces", ["workspace_id"], ["id"])
    op.create_index("ix_projects_workspace_id", "projects", ["workspace_id"])
    op.add_column("environments", sa.Column(
        "restricted", sa.Boolean(), nullable=False, server_default=sa.false()))
    # No foreign keys: entries outlive what they describe.
    for name in ("project_id", "workspace_id"):
        op.add_column("audit_logs", sa.Column(name, ID))
        op.create_index(f"ix_audit_logs_{name}", "audit_logs", [name])


def downgrade():
    for name in ("project_id", "workspace_id"):
        op.drop_index(f"ix_audit_logs_{name}", "audit_logs")
        op.drop_column("audit_logs", name)
    op.drop_column("environments", "restricted")
    op.drop_index("ix_projects_workspace_id", "projects")
    op.drop_constraint("fk_projects_workspace", "projects")
    op.drop_column("projects", "workspace_id")
    for table in ("ai_usage", "invitations", "memberships", "workspaces"):
        op.drop_table(table)
