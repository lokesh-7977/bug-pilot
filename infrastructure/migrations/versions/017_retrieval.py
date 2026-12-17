"""Knowledge records with a kind, an exact name, their headings, a version and lines."""
import sqlalchemy as sa
from alembic import op

revision = "017"
down_revision = "016"

TEXTS = {"kind": (20, "document"), "ref": (300, ""), "title": (300, ""), "before": (200, ""),
         "version": (100, "")}


def upgrade():
    for name, (length, default) in TEXTS.items():
        op.add_column("knowledge_chunks", sa.Column(
            name, sa.String(length), nullable=False, server_default=default))
    for name in ("line_start", "line_end"):
        op.add_column("knowledge_chunks", sa.Column(name, sa.Integer(), nullable=True))
    op.drop_constraint("knowledge_chunks_project_id_source_ordinal_key", "knowledge_chunks")
    op.create_unique_constraint("knowledge_chunks_place_key", "knowledge_chunks",
                                ["project_id", "kind", "source", "ordinal"])


def downgrade():
    op.execute("DELETE FROM knowledge_chunks WHERE kind <> 'document'")
    op.drop_constraint("knowledge_chunks_place_key", "knowledge_chunks")
    op.create_unique_constraint("knowledge_chunks_project_id_source_ordinal_key",
                                "knowledge_chunks", ["project_id", "source", "ordinal"])
    for name in (*TEXTS, "line_start", "line_end"):
        op.drop_column("knowledge_chunks", name)
