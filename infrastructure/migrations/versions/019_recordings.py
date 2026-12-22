"""Recordings of the browser in the database, next to the run and the defect that they show."""
import sqlalchemy as sa
from alembic import op

revision = "019"
down_revision = "018"


def upgrade():
    op.create_table(
        "recordings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("runs.id"), nullable=False),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("data", sa.LargeBinary(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("run_id", "name"),
    )
    # A video cannot be made smaller, and without compression PostgreSQL reads only the part that
    # was asked for.
    op.execute("ALTER TABLE recordings ALTER COLUMN data SET STORAGE EXTERNAL")


def downgrade():
    op.drop_table("recordings")
