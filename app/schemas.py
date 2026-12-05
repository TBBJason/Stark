"""
Pydantic response schemas for the STARK FastAPI backend.

Design note: schemas belong in their own module (not inline in `main.py`) so
multiple routers can share them and so Pydantic doesn't have to re-import
SQLAlchemy models on every route file.
"""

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
