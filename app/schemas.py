"""
Pydantic response schemas for the STARK FastAPI backend.

Design note: schemas belong in their own module (not inline in `main.py`) so
multiple routers can share them and so Pydantic doesn't have to re-import
SQLAlchemy models on every route file.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict


class MovieOut(BaseModel):
    """
    A single movie as returned to the frontend.

    Fields match what `frontend/src/App.jsx` already expects on movie cards:
    id, title, release_year, overview, poster_path, genres.
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    release_year: int | None
    overview: str | None
    poster_path: str | None
    genres: list[str]


class MatchupOut(BaseModel):
    """
    A head-to-head pair. Shape mirrors the frontend's `matchup` state:
    `{ movie_a, movie_b }`.
    """

    movie_a: MovieOut
    movie_b: MovieOut


class RatingSnapshot(BaseModel):
    """Glicko-2 state for one movie as returned to the frontend."""

    rating: float
    rd: float
    volatility: float
    conservative_score: float


class MatchSideResult(BaseModel):
    """
    One side of a submitted match result.

    `before` / `after` let the frontend animate the delta without
    recomputing Glicko-2 locally — mirrors the guest flow's `delta`
    object so the UI code can be shared.
    """

    movie_id: int
    before: RatingSnapshot
    after: RatingSnapshot


class MatchSubmitIn(BaseModel):
    """Body of POST /api/matchup/submit."""

    movie_a_id: int
    movie_b_id: int
    # 'a' = movie_a won, 'b' = movie_b won, 'draw' = tie.
    outcome: Literal["a", "b", "draw"]


class MatchSubmitOut(BaseModel):
    """Response from POST /api/matchup/submit."""

    movie_a: MatchSideResult
    movie_b: MatchSideResult


class RecommendationsOut(BaseModel):
    """
    Response for GET /api/recommendations.

    `state` explains WHY `movies` might be empty so the frontend can show
    the right onboarding message instead of a mystery blank list:
      - "ok": neighbours found, `movies` has results.
      - "cold_start": user has rated 0 movies; prompt them to Rank.
      - "awaiting_embeddings": user has rated movies, but none of their
        rated movies are embedded yet (hits us often right now because
        the backfill is only ~12%). Not the user's fault; the backfill
        will catch up.
      - "empty_catalogue": no movies in the whole catalogue have
        embeddings. Dev-only state.
    """

    state: Literal["ok", "cold_start", "awaiting_embeddings", "empty_catalogue"]
    movies: list[MovieOut]


class SearchOut(BaseModel):
    """Response for GET /api/search — free-text semantic search."""

    query: str
    movies: list[MovieOut]


class CatalogueMovieOut(BaseModel):
    """
    One row of the catalogue list.

    Extends MovieOut with `is_watched` so the frontend can paint the
    "Watched / Add to catalogue" button without a second lookup per row.
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    release_year: int | None
    overview: str | None
    poster_path: str | None
    genres: list[str]
    is_watched: bool


class CataloguePageOut(BaseModel):
    """Response for GET /api/movies."""

    items: list[CatalogueMovieOut]
    total: int
    total_pages: int
    watched_count: int


class GenreOut(BaseModel):
    """One row of GET /api/genres."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class CatalogueToggleOut(BaseModel):
    """Response for POST/DELETE /api/catalogue/{movie_id}."""

    movie_id: int
    is_watched: bool
    watched_count: int


class LeaderboardRowOut(BaseModel):
    """
    One row of the user's leaderboard. Mirrors the shape the guest flow
    builds client-side so the signed-in UI can reuse the same component.
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    title: str
    release_year: int | None
    overview: str | None
    poster_path: str | None
    genres: list[str]

    rating: float
    rd: float
    volatility: float
    conservative_score: float

    matches_played: int
    wins: int
    losses: int
    draws: int
