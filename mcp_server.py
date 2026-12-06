"""
STARK MCP server — stdio, single-user.

Wraps the same repository functions the REST API uses, so Claude Desktop
(or any MCP client) can reach the user's leaderboard and semantic-search
over the catalogue.

Design (ADR-006, ADR-010):
- One user. The target user id is read from `STARK_USER_ID`. No per-call
  auth; see ADR-006's "single-user assumption is load-bearing" warning.
  The day a second user exists, every tool here is a privilege-escalation
  surface and this server must gain per-user tokens.
- Stdio transport, launched by Claude Desktop via claude_desktop_config.
- Each tool opens a fresh `SessionLocal`, runs its repo call(s), and
  closes. One short DB transaction per tool, mirroring the REST handlers.
- Responses are compact dicts (`_compact_movie`). No `overview` by
  default — it inflates Claude's context on every neighbour search; one
  tool opt-in via `include_overview=True` for when the model actually
  needs the text to explain a pick.
- Mood / intent / conversational framing stays with Claude. This server
  returns 30-50 structured candidates and lets Claude reason.

Run manually for debugging: `python mcp_server.py`. Claude Desktop
launches the same way via stdio.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Iterator

from dotenv import load_dotenv
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from mcp.server.fastmcp import FastMCP

# Loading .env here mirrors app.database — the MCP server runs outside
# the FastAPI process, so it needs its own bootstrap.
load_dotenv()

from app.database import SessionLocal  # noqa: E402
from app.glicko2 import conservative_score as _conservative  # noqa: E402
from app.models import GlickoMatch, Movie, UserMovie  # noqa: E402
from app.repositories.retrieval import (  # noqa: E402
    find_similar_to_movie,
    search_by_query_text,
)


def _require_user_id() -> int:
    """
    Read STARK_USER_ID from the environment. Fail loud: an unset var
    would otherwise silently return an empty leaderboard, which looks
    like a bug in the tool rather than a config mistake.
    """
    raw = os.getenv("STARK_USER_ID")
    if not raw:
        raise RuntimeError(
            "STARK_USER_ID is not set. Add it to the env the MCP server "
            "is launched with (claude_desktop_config.json or your shell)."
        )
    try:
        return int(raw)
    except ValueError as exc:
        raise RuntimeError(
            f"STARK_USER_ID must be an integer, got {raw!r}."
        ) from exc


@contextmanager
def _db() -> Iterator[Session]:
    """One session per tool call, always closed. No sharing across calls."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def _compact_movie(m: Movie, *, include_overview: bool = False) -> dict:
    """Shape a Movie for MCP. Compact by default to keep Claude's tokens cheap."""
    out: dict = {
        "id": m.id,
        "title": m.title,
        "year": m.release_date.year if m.release_date else None,
        "genres": [g.name for g in m.genres],
    }
    if include_overview and m.overview:
        out["overview"] = m.overview
    return out


mcp = FastMCP("stark")


@mcp.tool()
def get_my_top_movies(limit: int = 10, include_overview: bool = False) -> list[dict]:
    """
    Return the current user's top-rated movies, ordered by conservative
    Glicko-2 score (r - 2·RD, high to low). Movies with fewer
    comparisons sort lower automatically.

    Args:
        limit: 1-50 results. Clamped.
        include_overview: Include the TMDB plot overview. Off by default
            because Claude usually doesn't need it until a user asks
            "why did I like this".
    """
    user_id = _require_user_id()
    limit = max(1, min(limit, 50))
    with _db() as db:
        stmt = (
            select(UserMovie, Movie)
            .join(Movie, Movie.id == UserMovie.movie_id)
            .where(UserMovie.user_id == user_id)
            .order_by(UserMovie.conservative_score.desc())
            .limit(limit)
            .options(selectinload(Movie.genres))
        )
        rows = db.execute(stmt).all()
        return [
            {
                **_compact_movie(movie, include_overview=include_overview),
                "rating": round(um.rating, 2),
                "rd": round(um.rating_deviation, 2),
                "conservative_score": round(um.conservative_score, 2),
                "wins": um.wins,
                "losses": um.losses,
                "draws": um.draws,
            }
            for um, movie in rows
        ]


@mcp.tool()
def find_similar(movie_id: int, limit: int = 20, include_overview: bool = False) -> list[dict]:
    """
    Nearest-neighbour movies to a seed, by embedding cosine distance.
    Excludes the seed itself. Returns [] if the seed has no embedding yet
    (backfill coverage is partial — see ADR-010).

    Args:
        movie_id: STARK movie id (from get_my_top_movies / search_movies).
        limit: 1-50 neighbours. Clamped.
        include_overview: As in get_my_top_movies.
    """
    limit = max(1, min(limit, 50))
    with _db() as db:
        neighbours = find_similar_to_movie(db, movie_id=movie_id, limit=limit)
        return [_compact_movie(m, include_overview=include_overview) for m in neighbours]


@mcp.tool()
def search_movies(query: str, limit: int = 20, include_overview: bool = False) -> list[dict]:
    """
    Free-text semantic search over the catalogue. The query is embedded
    with Gemini (RETRIEVAL_QUERY task type, ADR-007) and matched against
    stored catalogue embeddings.

    Use this to find candidates by mood, theme, or a described feel
    ("slow-burn neo-noir with jazz"). STARK returns candidates; YOU
    filter and explain.

    Args:
        query: 1-500 chars of free text.
        limit: 1-50 results. Clamped.
        include_overview: Include plot text — often useful here so you
            can see why a result matched.
    """
    query = query.strip()
    if not query:
        raise ValueError("Query must not be empty.")
    if len(query) > 500:
        raise ValueError("Query must be 500 chars or fewer.")
    limit = max(1, min(limit, 50))
    with _db() as db:
        results = search_by_query_text(db, query=query, limit=limit)
        return [_compact_movie(m, include_overview=include_overview) for m in results]


@mcp.tool()
def get_recent_picks(limit: int = 10) -> list[dict]:
    """
    The current user's most recent head-to-head picks, newest first.
    Shows which movie won, pre/post ratings for both sides, and when.

    Useful for "what have I been rating today" or diagnosing a surprising
    leaderboard shift.

    Args:
        limit: 1-50 matches. Clamped.
    """
    user_id = _require_user_id()
    limit = max(1, min(limit, 50))
    with _db() as db:
        stmt = (
            select(GlickoMatch)
            .where(GlickoMatch.user_id == user_id)
            .order_by(GlickoMatch.created_at.desc())
            .limit(limit)
            .options(
                selectinload(GlickoMatch.movie_a).selectinload(Movie.genres),
                selectinload(GlickoMatch.movie_b).selectinload(Movie.genres),
            )
        )
        matches = db.execute(stmt).scalars().all()
        return [
            {
                "created_at": m.created_at.isoformat(),
                "outcome": m.outcome,
                "movie_a": _compact_movie(m.movie_a),
                "movie_b": _compact_movie(m.movie_b),
                "movie_a_rating_before": round(m.movie_a_rating_before, 2),
                "movie_a_rating_after": round(m.movie_a_rating_after, 2),
                "movie_b_rating_before": round(m.movie_b_rating_before, 2),
                "movie_b_rating_after": round(m.movie_b_rating_after, 2),
            }
            for m in matches
        ]


if __name__ == "__main__":
    # Fail fast on config mistakes so Claude Desktop surfaces them at
    # startup instead of inside the first tool call.
    _require_user_id()
    mcp.run()
