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
import random
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.glicko2 import Rating, conservative_score, update_pair
from app.models import GlickoMatch, Movie, UserMovie


# Any pair the user has rated within this window won't be offered again.
# 72 hours is enough for a fresh perspective on the same two titles
# without starving a small catalogue of pairs entirely.
MATCHUP_COOLDOWN = timedelta(hours=72)


class NoEligiblePair(Exception):
    """Raised by `fetch_user_matchup` when every catalogue pair is on cooldown."""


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
    Pick two distinct movies from `user_id`'s catalogue to rank, honouring
    the pair-level cooldown.

    A pair is on cooldown if it appears in `glicko_matches` for this user
    within the last `MATCHUP_COOLDOWN` (72 hours), in either ordering —
    (a, b) and (b, a) are the same pair. Draws count too; the user has
    already rendered a verdict and 72h gives real breathing room.

    Returns:
    - `MatchSides` with two eligible movies if one exists.
    - `None` if the catalogue has fewer than two eligible entries (the
      handler surfaces "add films first").
    - Raises `NoEligiblePair` if the catalogue has 2+ entries but every
      pair is currently on cooldown (the handler surfaces "come back
      later"). This is distinct from None so the two UX messages don't
      have to collapse.

    Algorithm: pull the catalogue and the set of recent pairs in two
    queries, shuffle locally, return the first non-cooldown pair found.
    O(n²) worst case where n = catalogue size; fine while a personal
    catalogue stays in the hundreds. Revisit if n ever reaches
    thousands.
    """
    cutoff = datetime.utcnow() - MATCHUP_COOLDOWN
    recent_pairs = session.execute(
        select(GlickoMatch.movie_a_id, GlickoMatch.movie_b_id)
        .where(GlickoMatch.user_id == user_id)
        .where(GlickoMatch.created_at >= cutoff)
    ).all()
    cooldown: set[frozenset[int]] = {frozenset((a, b)) for a, b in recent_pairs}

    catalogue = list(
        session.execute(
            select(Movie)
            .join(UserMovie, UserMovie.movie_id == Movie.id)
            .where(UserMovie.user_id == user_id)
            .where(Movie.poster_path.is_not(None))
            .options(selectinload(Movie.genres))
        ).scalars().all()
    )
    if len(catalogue) < 2:
        return None

    # Shuffle so the first non-cooldown pair we encounter is random.
    random.shuffle(catalogue)
    for i, movie_a in enumerate(catalogue):
        for movie_b in catalogue[i + 1 :]:
            if frozenset((movie_a.id, movie_b.id)) not in cooldown:
                return MatchSides(movie_a=movie_a, movie_b=movie_b)

    # 2+ catalogue entries but every pair is in cooldown.
    raise NoEligiblePair


def fetch_leaderboard(
    session: Session, *, user_id: int, limit: int = 100
) -> list[tuple[Movie, UserMovie]]:
    """
    The user's catalogue ordered by Glicko-2 conservative score, high to
    low — their favourites with full per-row rating state.

    Used by `GET /api/leaderboard` to paint the Rank tab's leaderboard
    and by future UI that wants to show rating / RD / W-L-D together.
    Returns `(Movie, UserMovie)` pairs so the handler can shape both
    halves without a second query.

    `limit` is clamped at the handler. Movies are included even without
    poster_path — missing art is a display concern, not a leaderboard
    one.
    """
    stmt = (
        select(Movie, UserMovie)
        .join(UserMovie, UserMovie.movie_id == Movie.id)
        .where(UserMovie.user_id == user_id)
        .order_by(UserMovie.conservative_score.desc(), Movie.title.asc())
        .limit(limit)
        .options(selectinload(Movie.genres))
    )
    return [(movie, um) for movie, um in session.execute(stmt).all()]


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
