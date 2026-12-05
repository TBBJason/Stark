"""
Vector-retrieval repository.

Centralises every pgvector query. Called by both the REST layer
(`/api/recommendations`, `/api/movies/{id}/similar`) and (later) the MCP
server. Keeping the SQL here is what ADR-006 means by "share one repository
layer so Claude and the Recommendations tab never disagree."
"""

from __future__ import annotations

import numpy as np
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models import Movie, UserMovie


# Cosine distance in pgvector is `embedding <=> query`. Smaller = closer.
# SQLAlchemy exposes this on the pgvector `Vector` type as `.cosine_distance`.


def find_similar_to_movie(
    session: Session,
    *,
    movie_id: int,
    limit: int = 20,
    exclude_ids: set[int] | None = None,
) -> list[Movie]:
    """
    Nearest-neighbour search seeded by one movie's embedding.

    Used by "similar to this" cards and by the MCP `find_similar` tool.
    Returns `limit` movies ordered by cosine distance, excluding the seed
    itself and anything in `exclude_ids` (e.g. a user's already-watched
    catalogue).
    """
    seed_embedding = session.execute(
        select(Movie.embedding).where(Movie.id == movie_id)
    ).scalar_one_or_none()
    if seed_embedding is None:
        return []

    excluded = set(exclude_ids or set())
    excluded.add(movie_id)

    stmt = (
        select(Movie)
        .where(Movie.embedding.is_not(None))
        .where(Movie.id.notin_(excluded))
        .order_by(Movie.embedding.cosine_distance(seed_embedding))
        .limit(limit)
        .options(selectinload(Movie.genres))
    )
    return list(session.execute(stmt).scalars().all())


def search_by_vector(
    session: Session,
    *,
    query_vector: list[float],
    limit: int = 20,
    exclude_ids: set[int] | None = None,
) -> list[Movie]:
    """
    Generic vector search. Caller is responsible for producing `query_vector`
    (via `app.embeddings.embed_query` for text, or by averaging taste
    vectors for recommendations).
    """
    stmt = (
        select(Movie)
        .where(Movie.embedding.is_not(None))
        .order_by(Movie.embedding.cosine_distance(query_vector))
        .limit(limit)
        .options(selectinload(Movie.genres))
    )
    if exclude_ids:
        stmt = stmt.where(Movie.id.notin_(exclude_ids))
    return list(session.execute(stmt).scalars().all())


def taste_vector_for_user(
    session: Session,
    *,
    user_id: int,
    top_n: int = 20,
) -> tuple[list[float] | None, set[int]]:
    """
    Build a user's "taste vector" and the set of movies to exclude from
    recommendations (anything they've already compared).

    Weighting: each of the user's top-N movies by conservative score
    (`r − 2·RD`) contributes its embedding multiplied by its score. This
    biases toward movies we're both confident they love AND have enough
    comparisons to trust.

    Returns `(vector, watched_ids)`. If the user has no scored movies with
    embeddings, `vector` is `None` — caller should fall back to the
    unauthenticated/global ranking or a cold-start popularity list.
    """
    rows = session.execute(
        select(
            UserMovie.movie_id,
            UserMovie.conservative_score,
            Movie.embedding,
        )
        .join(Movie, Movie.id == UserMovie.movie_id)
        .where(UserMovie.user_id == user_id)
        .where(Movie.embedding.is_not(None))
        .order_by(UserMovie.conservative_score.desc())
        .limit(top_n)
    ).all()

    all_watched: set[int] = set(
        session.execute(
            select(UserMovie.movie_id).where(UserMovie.user_id == user_id)
        ).scalars().all()
    )

    if not rows:
        return None, all_watched

    # Weight by conservative score, then normalize to unit length so the
    # resulting vector is comparable to other unit-length embeddings under
    # cosine distance.
    embeddings = np.array([row.embedding for row in rows], dtype=np.float32)
    weights = np.array([row.conservative_score for row in rows], dtype=np.float32)
    # Shift weights to be non-negative — conservative_score can go below zero
    # for brand-new highly-uncertain movies (r=1500, RD=350 → score=800, but
    # a quickly-eroded rating could dip lower).
    weights = weights - weights.min() + 1.0
    weighted = (embeddings.T * weights).sum(axis=1)
    norm = np.linalg.norm(weighted)
    if norm == 0:
        return None, all_watched
    unit = weighted / norm
    return unit.tolist(), all_watched


def embedded_movie_count(session: Session) -> int:
    """Diagnostic: how many movies have embeddings populated."""
    return session.scalar(
        select(func.count(Movie.id)).where(Movie.embedding.is_not(None))
    ) or 0
