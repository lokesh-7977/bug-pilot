"""Requirements, source code analysis and edits of the application map."""
import sqlalchemy as sa
from alembic import op

revision = "010"
down_revision = "009"

ID = sa.String(36)
TIME = sa.DateTime(timezone=True)


def upgrade():
    op.add_column("projects", sa.Column("map_edits", sa.JSON()))
    op.create_table(
        "requirements",
        sa.Column("id", ID, primary_key=True),
        sa.Column("project_id", ID, sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("feature", sa.String(120), nullable=False),
        sa.Column("source", sa.String(500), nullable=False),
        sa.Column("line", sa.Integer()),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("history", sa.JSON(), nullable=False),
        sa.Column("created_at", TIME, nullable=False),
        sa.Column("updated_at", TIME, nullable=False),
        sa.UniqueConstraint("project_id", "number"),
    )
    op.create_table(
        "source_snapshots",
        sa.Column("id", ID, primary_key=True),
        sa.Column("project_id", ID, sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("name", sa.String(300), nullable=False),
        sa.Column("revision", sa.String(100), nullable=False),
        sa.Column("analysis", sa.JSON(), nullable=False),
        sa.Column("created_at", TIME, nullable=False),
    )
    for table in ("requirements", "source_snapshots"):
        op.create_index(f"ix_{table}_project_id", table, ["project_id"])


def downgrade():
    op.drop_table("source_snapshots")
    op.drop_table("requirements")
    op.drop_column("projects", "map_edits")
