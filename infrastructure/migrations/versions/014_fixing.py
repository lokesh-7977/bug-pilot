"""Who works on a finding, comments, and versions of the prompts for fixing it."""
import sqlalchemy as sa
from alembic import op

revision = "014"
down_revision = "013"

ID = sa.String(36)


def upgrade():
    with op.batch_alter_table("findings") as table:
        table.add_column(sa.Column("stage", sa.String(20), nullable=False, server_default="open"))
        table.add_column(sa.Column("assignee", sa.String(100), nullable=False, server_default=""))
        table.add_column(sa.Column("verify_run_id", ID))
    with op.batch_alter_table("finding_events") as table:
        table.add_column(sa.Column("kind", sa.String(10), nullable=False, server_default="status"))
        table.alter_column("note", type_=sa.Text(), existing_type=sa.String(500),
                           existing_nullable=False)
    op.create_table(
        "fix_prompts",
        sa.Column("id", ID, primary_key=True),
        sa.Column("project_id", ID, sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("group_key", sa.String(64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("mode", sa.String(20), nullable=False),
        sa.Column("origin", sa.String(10), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("actor", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("group_key", "version"),
    )
    op.create_index("ix_fix_prompts_project_id", "fix_prompts", ["project_id"])
    op.create_table(
        "fix_prompt_findings",
        sa.Column("prompt_id", ID, sa.ForeignKey("fix_prompts.id"), primary_key=True),
        sa.Column("finding_id", ID, sa.ForeignKey("findings.id"), primary_key=True),
    )
    op.create_index("ix_fix_prompt_findings_finding_id", "fix_prompt_findings", ["finding_id"])


def downgrade():
    op.drop_table("fix_prompt_findings")
    op.drop_table("fix_prompts")
    with op.batch_alter_table("finding_events") as table:
        table.drop_column("kind")
        # Long comments do not fit into the old column.
        table.alter_column("note", type_=sa.String(500), existing_type=sa.Text(),
                           existing_nullable=False, postgresql_using="left(note, 500)")
    with op.batch_alter_table("findings") as table:
        table.drop_column("verify_run_id")
        table.drop_column("assignee")
        table.drop_column("stage")
