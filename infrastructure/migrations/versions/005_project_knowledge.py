"""Project-scoped RAG source chunks."""
import sqlalchemy as sa
from alembic import op

revision = "005"
down_revision = "004"


def upgrade():
    op.create_table(
        "knowledge_chunks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("project_id", sa.String(36), sa.ForeignKey("projects.id"), nullable=False),
        sa.Column("source", sa.String(500), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("content", sa.String(12000), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.UniqueConstraint("project_id", "source", "ordinal"),
    )
    op.create_index("ix_knowledge_chunks_project_id", "knowledge_chunks", ["project_id"])


def downgrade():
    op.drop_table("knowledge_chunks")
