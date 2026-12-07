"""add_movie_popularity

Revision ID: 01f0169a7600
Revises: cd2db6082ada
Create Date: 2026-12-07

Adds `movies.popularity` so catalogue browse can rank by TMDB popularity
instead of the arbitrary insertion-order (`id ASC`) that was making the
new ingested titles invisible at the end of pagination.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '01f0169a7600'
down_revision: Union[str, Sequence[str], None] = 'cd2db6082ada'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Nullable with no default — existing rows get NULL until the next
    # `python api.py` run upserts their popularity from TMDB. The
    # catalogue ORDER BY treats NULL as "least popular" via NULLS LAST,
    # so pre-backfill rows still sort sensibly.
    op.add_column(
        'movies',
        sa.Column('popularity', sa.Float(), nullable=True),
    )
    # Index for ORDER BY popularity DESC NULLS LAST.
    op.create_index(
        'ix_movies_popularity_desc',
        'movies',
        [sa.literal_column('popularity DESC NULLS LAST')],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index('ix_movies_popularity_desc', table_name='movies')
    op.drop_column('movies', 'popularity')
