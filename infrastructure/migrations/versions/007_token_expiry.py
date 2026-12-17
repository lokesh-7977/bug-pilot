"""Expiry time for user tokens."""
import sqlalchemy as sa
from alembic import op

revision = "007"
down_revision = "006"


def upgrade():
    # Null means the token does not expire; only tokens issued before this migration have it.
    op.add_column("users", sa.Column("token_expires_at", sa.DateTime(timezone=True), nullable=True))


def downgrade():
    op.drop_column("users", "token_expires_at")
