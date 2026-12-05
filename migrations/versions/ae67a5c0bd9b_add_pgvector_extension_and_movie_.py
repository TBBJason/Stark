"""add_pgvector_extension_and_movie_embedding

Installs the pgvector extension in Neon, adds `movies.embedding vector(1536)`,
and builds an HNSW index over it for cosine-distance nearest-neighbour
queries. See ADR-006 for scope.

Revision ID: ae67a5c0bd9b
Revises: f36eba0f3c63
Create Date: 2026-12-05
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector


revision: str = 'ae67a5c0bd9b'
down_revision: Union[str, Sequence[str], None] = 'f36eba0f3c63'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Matches app.models.EMBEDDING_DIM. Kept as a literal in the migration so a
# later dimension change can be introduced via a new migration without this
# one silently changing shape.
EMBEDDING_DIM = 1536


def upgrade() -> None:
    """Upgrade schema."""
    # pgvector ships as a Postgres extension. Neon enables it on request;
    # IF NOT EXISTS keeps the migration idempotent across environments that
    # already have it installed (local dev, preview branches).
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    # Nullable so the catalogue stays queryable before the one-time backfill
    # (`python api.py --backfill-embeddings`) runs. Rows with NULL are
    # ignored by the IS NOT NULL filter in the retrieval repository.
    op.add_column(
        "movies",
        sa.Column(
            "embedding",
            Vector(EMBEDDING_DIM),
            nullable=True,
        ),
    )

    # HNSW index with `vector_cosine_ops` for cosine distance (`<=>`).
    # Why HNSW: approximate NN with ~95-99% recall, sub-millisecond queries
    # at our scale, and tolerates incremental inserts (unlike IVFFlat which
    # wants a trained centroid set). Defaults m=16, ef_construction=64 are
    # fine until the catalogue exceeds ~100k rows.
    op.execute(
        "CREATE INDEX ix_movies_embedding_hnsw "
        "ON movies USING hnsw (embedding vector_cosine_ops)"
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DROP INDEX IF EXISTS ix_movies_embedding_hnsw")
    op.drop_column("movies", "embedding")
    # Leave the extension in place — other tables or future migrations may
    # use it, and dropping it is cheap to redo but destructive if shared.
