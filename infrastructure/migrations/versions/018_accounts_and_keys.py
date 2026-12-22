"""Email and password for people, and encrypted keys for the services that BugPilot uses."""
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

revision = "018"
down_revision = "017"

users = sa.table("users", sa.column("id"), sa.column("token_hash"), sa.column("token_expires_at"))
credentials = sa.table("credentials", *(sa.column(name) for name in (
    "id", "user_id", "kind", "name", "secret_hash", "expires_at", "created_at")))


def upgrade():
    moment = sa.DateTime(timezone=True)
    op.add_column("users", sa.Column("email", sa.String(254), nullable=True))
    op.add_column("users", sa.Column("password_hash", sa.String(300), nullable=True))
    op.create_unique_constraint("users_email_key", "users", ["email"])
    op.create_table(
        "credentials",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("kind", sa.String(10), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("secret_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", moment, nullable=True),
        sa.Column("created_at", moment, nullable=False),
    )
    op.create_index("ix_credentials_user_id", "credentials", ["user_id"])
    # Access tokens go on working for the tools that use them.
    connection = op.get_bind()
    for row in connection.execute(sa.select(users)).all():
        connection.execute(credentials.insert().values(
            id=str(uuid4()), user_id=row.id, kind="tool", name="Earlier access token",
            secret_hash=row.token_hash, expires_at=row.token_expires_at, created_at=sa.func.now()))
    op.drop_column("users", "token_hash")
    op.drop_column("users", "token_expires_at")
    op.create_table(
        "connections",
        sa.Column("name", sa.String(20), primary_key=True),
        sa.Column("options", sa.JSON(), nullable=False),
        sa.Column("secret", sa.Text(), nullable=True),
        sa.Column("hint", sa.String(8), nullable=False),
        sa.Column("updated_by", sa.String(100), nullable=False),
        sa.Column("updated_at", moment, nullable=False),
    )


def downgrade():
    op.drop_table("connections")
    op.add_column("users", sa.Column("token_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("token_hash", sa.String(64), nullable=True))
    # Whoever had no token gets a value that no token has.
    op.execute("""UPDATE users SET token_hash = COALESCE((SELECT secret_hash FROM credentials
        WHERE user_id = users.id AND kind = 'tool' ORDER BY created_at LIMIT 1), users.id),
        token_expires_at = (SELECT expires_at FROM credentials
        WHERE user_id = users.id AND kind = 'tool' ORDER BY created_at LIMIT 1)""")
    op.drop_table("credentials")
    op.execute("DELETE FROM users WHERE id = 'operator'")
    op.alter_column("users", "token_hash", nullable=False)
    op.create_unique_constraint("users_token_hash_key", "users", ["token_hash"])
    op.drop_constraint("users_email_key", "users")
    op.drop_column("users", "password_hash")
    op.drop_column("users", "email")
