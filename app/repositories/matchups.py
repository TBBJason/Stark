"""
Repository functions for pairwise movie matchups.

Why a repository (not a route): the ranking endpoints will grow — guest random
pairs today, signed-in catalogue pairs tomorrow, closeness-of-rating pairs
once Glicko-2 lands. Keeping the SQL here lets `main.py` stay a thin routing
layer and makes each query independently testable.
"""

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models import Movie


def fetch_two_random_movies(session: Session) -> list[Movie]:
    """
    Return two distinct random movies from the full catalogue, with their
    genres eager-loaded. Used by GET /api/matchup/random.
    """
    stmt = (
        select(Movie)
        .where(Movie.poster_path.is_not(None))
        .order_by(func.random())
        .limit(2)
        .options(selectinload(Movie.genres))
    )
    return list(session.execute(stmt).scalars().all())


def fetch_showcase_pool(
    session: Session,
    *,
    year_count: int = 20,
) -> list[Movie]:
    """
    One movie per year for the last `year_count` full years.

    Used by GET /api/matchup/showcase — the curated pool the guest "Try it"
    flow draws pairs from. Picks the lowest `id` per year as a proxy for
    popularity (the TMDB ingest runs with `sort_by=popularity.desc`, so
    within a single year's ingest batch, lower id ≈ more popular).

    Years missing a movie (e.g. the current partial year) are silently
    dropped, so the result may have fewer than `year_count` entries.
    """
    current_year = date.today().year
    # Last `year_count` complete years: current_year - year_count ..
    # current_year - 1. Excludes the current year, which is partial.
    years = list(range(current_year - year_count, current_year))

    # One query via DISTINCT ON (EXTRACT(year ...)) — Postgres-specific but
    # we're committed to Postgres (Neon).
    year_expr = func.extract("year", Movie.release_date)
    stmt = (
        select(Movie)
        .where(Movie.poster_path.is_not(None))
        .where(year_expr.in_(years))
        .distinct(year_expr)
        .order_by(year_expr, Movie.id.asc())
        .options(selectinload(Movie.genres))
    )
    movies = list(session.execute(stmt).scalars().all())
    # Sort descending by release year so the newest shows first in logs /
    # debugging; frontend will shuffle anyway.
    movies.sort(key=lambda m: m.release_date or date.min, reverse=True)
    return movies
