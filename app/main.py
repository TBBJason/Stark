"""
FastAPI application entry point.

Exposed as `app` and re-exported from the repo-root `api.py` for Vercel,
which routes `/api/*` -> `api:app` per `vercel.json`.

Local development:
    uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

Guest matchups (M1): the first endpoint, intentionally unauthenticated, so
a visitor can rank a few random pairs before signing up.
"""

from collections.abc import Generator
from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import Movie
from app.repositories.matchups import fetch_two_random_movies
from app.repositories.retrieval import (
    embedded_movie_count,
    find_similar_to_movie,
    search_by_vector,
    taste_vector_for_user,
)
from app.schemas import MatchupOut, MovieOut

app = FastAPI(title="STARK", version="0.1.0")


def get_db() -> Generator[Session, None, None]:
    """
    Dependency that yields a SQLAlchemy session for one request.

    FastAPI calls this via `Depends(get_db)`, reads the yielded value, then
    re-enters the generator after the response is sent so the `finally`
    block runs. The session is returned to the connection pool, not closed —
    `SessionLocal` is a sessionmaker, not a raw connection.
    """
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def _movie_to_out(movie: Movie) -> MovieOut:
    """
    Shape one Movie ORM row into the MovieOut response schema.

    Why not just `MovieOut.model_validate(movie)`? Two reasons:
    - The frontend wants `release_year` (int) but the DB stores
      `release_date` (date), so we extract the year here.
    - `genres` on the ORM is a list of Genre objects; the frontend wants a
      flat list of genre name strings.
    """
    return MovieOut(
        id=movie.id,
        title=movie.title,
        release_year=movie.release_date.year if movie.release_date else None,
        overview=movie.overview,
        poster_path=movie.poster_path,
        genres=[g.name for g in movie.genres],
    )


@app.get("/api/matchup/random", response_model=MatchupOut)
def get_random_matchup(db: Session = Depends(get_db)) -> MatchupOut:
    """
    Return two random movies from the full catalogue (no auth required).

    Used by the guest ranking flow on the landing page. Each call is
    stateless; the frontend tracks ratings client-side in localStorage.
    """
    movies = fetch_two_random_movies(db)
    if len(movies) < 2:
        raise HTTPException(
            status_code=503,
            detail="Catalogue has fewer than two eligible movies.",
        )
    return MatchupOut(
        movie_a=_movie_to_out(movies[0]),
        movie_b=_movie_to_out(movies[1]),
    )


@app.get("/api/movies/{movie_id}/similar", response_model=list[MovieOut])
def get_similar_movies(
    movie_id: int,
    limit: int = 20,
    db: Session = Depends(get_db),
) -> list[MovieOut]:
    """
    Nearest-neighbour movies to a seed, by embedding cosine distance.

    Public — used both by "similar to this" cards in the frontend and by
    the MCP `find_similar` tool (same repository function, per ADR-006).
    503 if the seed has no embedding yet (backfill hasn't run).
    """
    limit = max(1, min(limit, 50))
    neighbours = find_similar_to_movie(db, movie_id=movie_id, limit=limit)
    if not neighbours:
        # Distinguish "seed unknown" from "seed has no embedding yet".
        seed = db.get(Movie, movie_id)
        if seed is None:
            raise HTTPException(status_code=404, detail="Movie not found.")
        if seed.embedding is None:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Seed movie has no embedding yet. Run "
                    "`python api.py --backfill-embeddings` first."
                ),
            )
    return [_movie_to_out(m) for m in neighbours]


@app.get("/api/recommendations", response_model=list[MovieOut])
def get_recommendations(
    user_id: int,
    limit: int = 20,
    db: Session = Depends(get_db),
) -> list[MovieOut]:
    """
    Personalised recommendations from the user's taste vector.

    `user_id` is a query parameter TODO: replace with a `Depends(current_user)`
    once JWT auth lands (see ADR-006's single-user caveat). Exposed as a
    query param today so the Recommendations tab, CLI debugging, and future
    MCP wiring can all hit the same endpoint.
    """
    limit = max(1, min(limit, 50))
    vector, watched = taste_vector_for_user(db, user_id=user_id)
    if vector is None:
        # Cold start: nothing to anchor a taste vector on. Return empty;
        # frontend shows the onboarding prompt directing the user to Rank.
        if embedded_movie_count(db) == 0:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Embeddings not populated. Run "
                    "`python api.py --backfill-embeddings` first."
                ),
            )
        return []
    neighbours = search_by_vector(
        db,
        query_vector=vector,
        limit=limit,
        exclude_ids=watched,
    )
    return [_movie_to_out(m) for m in neighbours]
