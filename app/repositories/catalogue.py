"""
Catalogue repository — browse the full movie list from a signed-in user's
perspective, with their "watched" flag joined in.

"Watched" today means "has a `user_movies` row". Adding a movie creates
one at the ORM defaults (rating 1500, RD 350, σ 0.06, cons_score 800);
removing deletes it. Any match submits later mutate the same row. See
AGENTS.md note from 2026-12-06 and the user's confirmation that this is
intentional for now.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import and_, case, delete, exists, func, select
from sqlalchemy.orm import Session, selectinload

from app.models import Genre, Movie, MovieGenre, UserMovie


@dataclass(frozen=True)
class CataloguePage:
    """Paginated catalogue query result."""

    items: list[tuple[Movie, bool]]  # (movie, is_watched)
    total: int
    total_pages: int
    watched_count: int


def _watched_count(session: Session, *, user_id: int) -> int:
    return session.scalar(
        select(func.count(UserMovie.id)).where(UserMovie.user_id == user_id)
    ) or 0


def fetch_catalogue_page(
    session: Session,
    *,
    user_id: int,
    page: int = 1,
    page_size: int = 20,
    query: str | None = None,
    genre_id: int | None = None,
    status: str = "all",
) -> CataloguePage:
    """
    Paginated catalogue list with the user's watched flag.

    Filters:
    - `query`: case-insensitive title substring (ILIKE %q%). Stripped and
      ignored if empty/whitespace.
    - `genre_id`: STARK `genres.id` (not the TMDB id). Movie must have the
      genre in its `movie_genres` links.
    - `status`: "all" (everything), "watched" (user has a user_movies row),
      "unwatched" (user does NOT have one).

    Returns the page plus total count and `watched_count` so the frontend
    can show "N / total watched" without a second request.

    Pagination:
    - page and page_size are 1-indexed and clamped: page ≥ 1, 1 ≤ page_size
      ≤ 100. page beyond `total_pages` returns an empty items list but
      still-correct totals (so a stale URL doesn't 500 the dashboard).
    """
    page = max(1, page)
    page_size = max(1, min(page_size, 100))

    # `is_watched` is a correlated EXISTS subquery. Cheaper than LEFT JOIN
    # for our page size (20): one index lookup per returned row against
    # uq_user_movies_user_movie.
    user_has_movie = (
        select(UserMovie.id)
        .where(
            UserMovie.user_id == user_id,
            UserMovie.movie_id == Movie.id,
        )
        .exists()
    )
    is_watched_col = case((user_has_movie, True), else_=False).label("is_watched")

    stmt = select(Movie, is_watched_col)
    count_stmt = select(func.count(Movie.id.distinct()))

    # Apply filters to both.
    filters = []
    if query:
        q = query.strip()
        if q:
            # Escape ILIKE metacharacters so '%' in a user query doesn't match
            # everything. One backslash in SQL = two in a Python string.
            escaped = (
                q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            )
            filters.append(Movie.title.ilike(f"%{escaped}%", escape="\\"))
    if genre_id is not None:
        # Movie must have a link to this genre_id. EXISTS is cleaner than a
        # JOIN here because we want one row per movie regardless of how
        # many genres it carries.
        filters.append(
            select(MovieGenre.movie_id)
            .where(
                MovieGenre.movie_id == Movie.id,
                MovieGenre.genre_id == genre_id,
            )
            .exists()
        )
    if status == "watched":
        filters.append(user_has_movie)
    elif status == "unwatched":
        filters.append(~user_has_movie)
    elif status != "all":
        raise ValueError(
            f"Invalid status {status!r} (want 'all', 'watched', 'unwatched')."
        )

    if filters:
        stmt = stmt.where(and_(*filters))
        count_stmt = count_stmt.where(and_(*filters))

    total = session.scalar(count_stmt) or 0
    total_pages = max(1, (total + page_size - 1) // page_size)

    rows = session.execute(
        stmt
        .order_by(Movie.id.asc())  # Stable order — same page reload shows same list.
        .offset((page - 1) * page_size)
        .limit(page_size)
        .options(selectinload(Movie.genres))
    ).all()

    items: list[tuple[Movie, bool]] = [(row[0], bool(row[1])) for row in rows]
    return CataloguePage(
        items=items,
        total=total,
        total_pages=total_pages,
        watched_count=_watched_count(session, user_id=user_id),
    )


def list_genres(session: Session) -> list[Genre]:
    """All genres, alphabetical. Small table (~20 rows); no pagination."""
    return list(
        session.execute(select(Genre).order_by(Genre.name.asc()))
        .scalars()
        .all()
    )


def add_to_catalogue(
    session: Session, *, user_id: int, movie_id: int
) -> tuple[bool, int]:
    """
    Add `movie_id` to `user_id`'s catalogue. Idempotent: calling twice is
    a no-op on the second call.

    Returns `(created, watched_count)`:
    - `created` is True if a new row was inserted, False if it already
      existed. The handler can distinguish 201 vs 200 if it cares.
    - `watched_count` is the new total so the frontend doesn't need a
      round-trip to refresh its counter.

    Does NOT verify the movie exists — the handler should 404 up front if
    it doesn't. If this function is called with a bogus `movie_id`, the
    FK on `user_movies.movie_id` will raise IntegrityError and the
    transaction rolls back.
    """
    existing = session.execute(
        select(UserMovie.id).where(
            UserMovie.user_id == user_id,
            UserMovie.movie_id == movie_id,
        )
    ).scalar_one_or_none()
    if existing is not None:
        return False, _watched_count(session, user_id=user_id)

    session.add(UserMovie(user_id=user_id, movie_id=movie_id))
    session.flush()
    return True, _watched_count(session, user_id=user_id)


def remove_from_catalogue(
    session: Session, *, user_id: int, movie_id: int
) -> tuple[bool, int]:
    """
    Remove `movie_id` from `user_id`'s catalogue. Idempotent.

    Returns `(deleted, watched_count)`. `deleted` is True if a row went
    away, False if there was nothing to remove.

    Deletion cascades via `ondelete="CASCADE"` on `glicko_matches.user_id`
    is NOT how this works — `glicko_matches` rows are not deleted when a
    user_movies row goes; they're an immutable audit log keyed on user_id
    and movie_id. If the user re-adds the movie later, its rating state
    starts fresh (defaults) but the old match history remains in
    glicko_matches as a record of what they did. Consider that if the
    "re-add" story ever needs different behaviour.
    """
    result = session.execute(
        delete(UserMovie).where(
            UserMovie.user_id == user_id,
            UserMovie.movie_id == movie_id,
        )
    )
    deleted = (result.rowcount or 0) > 0
    return deleted, _watched_count(session, user_id=user_id)


def movie_exists(session: Session, *, movie_id: int) -> bool:
    """Diagnostic: used by the handler to 404 before attempting a write."""
    return session.scalar(
        select(exists().where(Movie.id == movie_id))
    ) or False
