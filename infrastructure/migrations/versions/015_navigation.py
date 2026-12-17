"""Navigation memory: places of an application and the ways between them."""
import sqlalchemy as sa
from alembic import op

revision = "015"
down_revision = "014"

ID = sa.String(36)
TIME = sa.DateTime(timezone=True)


def upgrade():
    for name in ("nav_places", "nav_moves"):
        op.create_table(
            name,
            sa.Column("id", ID, primary_key=True),
            sa.Column("project_id", ID, sa.ForeignKey("projects.id"), nullable=False),
            sa.Column("scope_key", sa.String(64), nullable=False),
            sa.Column("scope", sa.JSON(), nullable=False),
            sa.Column("key", sa.String(64), nullable=False),
            sa.Column("status", sa.String(20), nullable=False),
            sa.Column("data", sa.JSON(), nullable=False),
            sa.Column("first_run_id", ID, nullable=False),
            sa.Column("last_run_id", ID, nullable=False),
            sa.Column("first_seen", TIME, nullable=False),
            sa.Column("last_seen", TIME, nullable=False),
            sa.UniqueConstraint("project_id", "scope_key", "key"),
        )


def downgrade():
    op.drop_table("nav_moves")
    op.drop_table("nav_places")
