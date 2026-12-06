"""
Repository for a signed-in user's matchup lifecycle.

Two operations:
- `fetch_user_matchup` — pick a pair of movies to show next.
- `apply_match_result` — upsert `user_movies` for both sides and append
  one `glicko_matches` snapshot, all in one transaction.

Keeping this layer thin and side-effect-free except through the Session
is how we keep the REST handler and the (future) MCP tool consistent —
per ADR-006, retrieval logic lives in `app/repositories/`, not in the
route.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.glicko2 import Rating, conservative_score, update_pair
from app.models import GlickoMatch, Movie, UserMovie


@dataclass(frozen=True)
class MatchSides:
    """Both sides of a matchup. Movies are ORM instances with genres loaded."""

    movie_a: Movie
    movie_b: Movie


@dataclass(frozen=True)
class AppliedMatch:
    """Outcome of `apply_match_result` — what the frontend needs to animate."""

    movie_a_before: Rating
    movie_a_after: Rating
    movie_b_before: Rating
    movie_b_after: Rating


# Outcomes mirror the DB check constraint on `glicko_matches.outcome`.
# 'a' = movie_a won, 'b' = movie_b won, 'draw' = tie.
Outcome = str  # Literal['a', 'b', 'draw'] — kept loose for Pydantic validation.


def fetch_user_matchup(session: Session, *, user_id: int) -> MatchSides | None:
    """
    Pick two distinct movies from the full catalogue for `user_id` to rank.

    First pass: random sampling from the full catalogue filtered to
    movies with posters. This is deliberately NOT biased by existing
    user_movies yet — early signed-in users have zero entries, and random
    pairs give the widest exploration signal. A follow-up ADR can swap
    this for a high-RD-preferring strategy once there's enough data to
    tune it empirically.

    Returns None if the catalogue has fewer than two eligible movies
    (should only fire on a fresh dev DB).
    """
    # ORDER BY random() + LIMIT 2 is fine at ~7k rows. If the catalogue
    # grows past ~1M, switch to TABLESAMPLE.
    stmt = (
        select(Movie)
        .where(Movie.poster_path.is_not(None))
        .order_by(func.random())
        .limit(2)
        .options(selectinload(Movie.genres))
    )
    movies = list(session.execute(stmt).scalars().all())
    if len(movies) < 2:
        return None
    return MatchSides(movie_a=movies[0], movie_b=movies[1])


def _get_or_create_user_movie(
    session: Session, *, user_id: int, movie_id: int
) -> UserMovie:
    """
    Fetch the user's row for this movie, or create one at defaults. The
    `defaults` for rating/RD/σ/conservative_score live in the ORM column
    definitions (`UserMovie`), so we just construct the row and let the
    defaults apply.
    """
    row = session.execute(
        select(UserMovie).where(
            UserMovie.user_id == user_id,
            UserMovie.movie_id == movie_id,
        )
    ).scalar_one_or_none()
    if row is not None:
        return row
    row = UserMovie(user_id=user_id, movie_id=movie_id)
    session.add(row)
    # Flush so the defaults populate on the Python object AND the row
    # has an id if we need it downstream in this txn.
    session.flush()
    return row


def _as_rating(row: UserMovie) -> Rating:
    return Rating(
        rating=row.rating,
        rd=row.rating_deviation,
        volatility=row.volatility,
    )


def _score_from_outcome(outcome: str) -> float:
    """Convert DB outcome enum ('a'|'b'|'draw') to a Glicko-2 score for A."""
    if outcome == "a":
        return 1.0
    if outcome == "b":
        return 0.0
    if outcome == "draw":
        return 0.5
    raise ValueError(f"Invalid outcome: {outcome!r}")


def apply_match_result(
    session: Session,
    *,
    user_id: int,
    movie_a_id: int,
    movie_b_id: int,
    outcome: str,
) -> AppliedMatch:
    """
    Update both sides' Glicko-2 state and append an immutable
    `glicko_matches` snapshot. All in one transaction — caller is
    responsible for the commit so the HTTP handler controls error
    boundaries.

    Guarantees:
    - The two sides are updated against each OTHER'S pre-match state
      (see `update_pair`), not their post-match state. The symmetry test
      in `tests/test_glicko2.py` pins this invariant.
    - Counters (wins/losses/draws/matches_played) stay consistent with
      the outcome on both sides.
    - `conservative_score` is recomputed from the new (rating, RD) so the
      `ix_user_movies_user_conservative_score` index stays accurate.

    Raises ValueError on invalid outcome or self-match.
    """
    if movie_a_id == movie_b_id:
        raise ValueError("movie_a and movie_b must be distinct.")
    score_a = _score_from_outcome(outcome)  # raises on bad input

    row_a = _get_or_create_user_movie(
        session, user_id=user_id, movie_id=movie_a_id
    )
    row_b = _get_or_create_user_movie(
        session, user_id=user_id, movie_id=movie_b_id
    )

    before_a = _as_rating(row_a)
    before_b = _as_rating(row_b)
    after_a, after_b = update_pair(before_a, before_b, score=score_a)

    now = datetime.utcnow()

    # Apply new state to A.
    row_a.rating = after_a.rating
    row_a.rating_deviation = after_a.rd
    row_a.volatility = after_a.volatility
    row_a.conservative_score = conservative_score(after_a)
    row_a.matches_played += 1
    if outcome == "a":
        row_a.wins += 1
    elif outcome == "b":
        row_a.losses += 1
    else:
        row_a.draws += 1
    row_a.updated_at = now

    # Apply new state to B.
    row_b.rating = after_b.rating
    row_b.rating_deviation = after_b.rd
    row_b.volatility = after_b.volatility
    row_b.conservative_score = conservative_score(after_b)
    row_b.matches_played += 1
    if outcome == "b":
        row_b.wins += 1
    elif outcome == "a":
        row_b.losses += 1
    else:
        row_b.draws += 1
    row_b.updated_at = now

    # Append the immutable audit row with full pre/post snapshots.
    session.add(
        GlickoMatch(
            user_id=user_id,
            movie_a_id=movie_a_id,
            movie_b_id=movie_b_id,
            outcome=outcome,
            movie_a_rating_before=before_a.rating,
            movie_a_rd_before=before_a.rd,
            movie_a_volatility_before=before_a.volatility,
            movie_a_rating_after=after_a.rating,
            movie_a_rd_after=after_a.rd,
            movie_a_volatility_after=after_a.volatility,
            movie_b_rating_before=before_b.rating,
            movie_b_rd_before=before_b.rd,
            movie_b_volatility_before=before_b.volatility,
            movie_b_rating_after=after_b.rating,
            movie_b_rd_after=after_b.rd,
            movie_b_volatility_after=after_b.volatility,
        )
    )
    # Caller commits. We flush so ORM identity-map state is coherent for
    # any post-write reads the handler does before commit.
    session.flush()

    return AppliedMatch(
        movie_a_before=before_a,
        movie_a_after=after_a,
        movie_b_before=before_b,
        movie_b_after=after_b,
    )
