"""
Repository functions for pairwise movie matchups.

Why a repository (not a route): the ranking endpoints will grow — guest random
pairs today, signed-in catalogue pairs tomorrow, closeness-of-rating pairs
once Glicko-2 lands. Keeping the SQL here lets `main.py` stay a thin routing
layer and makes each query independently testable.
"""

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models import Movie


def fetch_two_random_movies(session: Session) -> list[Movie]:
    """
    Return two distinct random movies from the full catalogue, with their
    genres eager-loaded.

    Used by GET /api/matchup/random (guest / unauthenticated matchups).

    Concepts you'll use:
    - `select(Movie)` — SQLAlchemy 2.0-style select; returns Row objects.
    - `func.random()` — Postgres RANDOM() wrapped as a SQLAlchemy function.
      Evaluated once per row; good enough at 7k rows (seq scan + sort).
      If the table ever grows past ~1M rows, switch to TABLESAMPLE or a
      random-offset approach.
    - `selectinload(Movie.genres)` — eagerly loads the many-to-many `genres`
      relationship in a second query (instead of N+1 lazy loads per movie).
    - `.scalars().all()` — unwraps single-entity Row objects into model
      instances, then materializes into a list.

    Filter: skip rows where `poster_path IS NULL` — the frontend shows a
    poster in the matchup UI, so pairs without art would look broken.

    Returns:
        A list of exactly 2 Movie instances. (The query LIMIT guarantees
        this; caller treats fewer-than-2 as an edge case to surface a 503.)
    """
    stmt = (
        select(Movie)
        .where(Movie.poster_path.is_not(None))
        .order_by(func.random())
        .limit(2)
        .options(selectinload(Movie.genres))
    )
    return list(session.execute(stmt).scalars().all())
