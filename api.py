"""
Vercel entry point AND TMDB ingestion CLI.

- Vercel routes `/api/*` to `api:app` per `vercel.json`, so the FastAPI
  instance must be importable as `api.app`. We re-export it from
  `app.main` here.
- The same module still works as a CLI for one-time data tasks:

Usage:
    # Populate `poster_path` for existing movies in Neon where poster_path IS NULL:
    python api.py --backfill-posters

    # Run standard year-by-year TMDB discovery ingestion:
    python api.py
"""

import argparse
import os
import time
from collections.abc import Iterator
from typing import Any

import requests
import tmdbsimple as tmdb
from dotenv import load_dotenv
from sqlalchemy import func, select

from app.database import SessionLocal
from app.embeddings import (
    EMBED_BATCH_SIZE,
    batches,
    embed_texts,
    movie_embedding_text,
)
from app.main import app  # noqa: F401 — re-exported for Vercel (`api:app`)
from app.models import Movie
from app.repositories.genres import replace_movie_genres, upsert_genres
from app.repositories.movies import upsert_movies
from normalize_data import normalize_genres, normalize_movies

load_dotenv()

# TMDB config is only needed for the CLI ingest paths — Vercel imports
# this module to grab `app` and never calls the ingest code, so we
# defer the key check to `_configure_tmdb()` which runs from __main__
# only. Previously this validation lived at module scope and crashed
# the serverless function because TMDB_API_KEY isn't (and shouldn't be)
# set in production.
tmdb.REQUESTS_TIMEOUT = (3.05, 20)


def _configure_tmdb() -> None:
    """Load TMDB_API_KEY into the shared tmdb client. Call before any
    CLI path that hits the TMDB API."""
    api_key = os.getenv("TMDB_API_KEY")
    if not api_key:
        raise ValueError("TMDB_API_KEY not found in environment variables.")
    tmdb.API_KEY = api_key


def fetch_movie_page(year: int, page: int = 1) -> dict[str, Any]:
    """Fetch a single page of popular English-language movies for a release year."""
    discover = tmdb.Discover()
    return discover.movie(
        primary_release_date_gte=f"{year}-01-01",
        primary_release_date_lte=f"{year}-12-31",
        sort_by="popularity.desc",
        include_adult=False,
        include_video=False,
        language="en-US",
        with_original_language="en",
        page=page,
    )


def fetch_movie_pages(
    year: int,
    max_pages: int | None = None,
) -> Iterator[dict[str, Any]]:
    """Yield paginated TMDB Discover responses for a given year.

    Handles TMDB 429s with Retry-After honouring. TMDB caps Discover at
    page 500; if a year has fewer total pages than `max_pages`, we stop
    early naturally via the `total_pages` check.
    """
    page = 1
    while True:
        try:
            response = fetch_movie_page(year=year, page=page)
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else None
            if status == 429:
                retry_after = int(exc.response.headers.get("Retry-After", "5"))
                print(f"[429] year={year} page={page}: sleeping {retry_after}s")
                time.sleep(retry_after)
                continue
            raise
        yield response

        total_pages = int(response["total_pages"])
        if page >= total_pages:
            break
        if max_pages is not None and page >= max_pages:
            break
        page += 1
        page += 1


def fetch_movie_genres() -> list[dict[str, Any]]:
    """Fetch TMDB's canonical movie genre list."""
    response = tmdb.Genres().movie_list(language="en-US")
    return response.get("genres", [])


def backfill_movie_posters(
    batch_size: int = 50,
    delay_seconds: float = 0.28,
) -> None:
    """
    One-time idempotent backfill populating `movies.poster_path` from TMDB.

    Queries all existing movies where `poster_path IS NULL`, fetches
    `/movie/{tmdb_id}`, and commits updates in batches of `batch_size` so
    progress is preserved across runs.
    """
    with SessionLocal() as session:
        targets = session.execute(
            select(Movie.id, Movie.tmdb_id, Movie.title)
            .where(Movie.poster_path.is_(None))
            .order_by(Movie.id.asc())
        ).all()

    total_targets = len(targets)
    if total_targets == 0:
        print("All movies already have a poster_path populated.")
        return

    print(
        f"Found {total_targets} movies missing poster_path. "
        f"Starting TMDB backfill..."
    )

    updated_count = 0
    missing_on_tmdb = 0
    error_count = 0

    for idx in range(0, total_targets, batch_size):
        batch = targets[idx : idx + batch_size]

        with SessionLocal.begin() as session:
            for movie_id, tmdb_id, title in batch:
                try:
                    info = tmdb.Movies(tmdb_id).info(language="en-US")
                    poster_path = info.get("poster_path")

                    if poster_path:
                        movie_obj = session.get(Movie, movie_id)
                        if movie_obj:
                            movie_obj.poster_path = poster_path
                            updated_count += 1
                    else:
                        missing_on_tmdb += 1

                except requests.HTTPError as exc:
                    status_code = (
                        exc.response.status_code
                        if exc.response is not None
                        else None
                    )
                    if status_code == 429:
                        # Respect TMDB rate-limit back-off and retry once.
                        retry_after = int(
                            exc.response.headers.get("Retry-After", "5")
                        )
                        print(
                            f"Rate limited by TMDB; sleeping {retry_after}s..."
                        )
                        time.sleep(retry_after)
                        try:
                            info = tmdb.Movies(tmdb_id).info(language="en-US")
                            poster_path = info.get("poster_path")
                            if poster_path:
                                movie_obj = session.get(Movie, movie_id)
                                if movie_obj:
                                    movie_obj.poster_path = poster_path
                                    updated_count += 1
                        except Exception as retry_exc:
                            error_count += 1
                            print(
                                f"[ERROR] Retry failed for tmdb_id={tmdb_id} "
                                f"({title}): {retry_exc}"
                            )
                    else:
                        error_count += 1
                        print(
                            f"[WARN] HTTP {status_code} for tmdb_id={tmdb_id} "
                            f"({title})"
                        )

                except Exception as exc:
                    error_count += 1
                    print(
                        f"[ERROR] Unexpected error for tmdb_id={tmdb_id} "
                        f"({title}): {exc}"
                    )

                time.sleep(delay_seconds)

        processed_so_far = min(idx + batch_size, total_targets)
        print(
            f"Progress: {processed_so_far}/{total_targets} | "
            f"Updated: {updated_count} | "
            f"No Poster on TMDB: {missing_on_tmdb} | "
            f"Errors: {error_count}"
        )

    with SessionLocal() as session:
        total_with_posters = session.scalar(
            select(func.count(Movie.id)).where(Movie.poster_path.is_not(None))
        )
        total_movies = session.scalar(select(func.count(Movie.id)))

    print(
        f"\nBackfill complete. "
        f"Movies with poster_path: {total_with_posters}/{total_movies}"
    )


def backfill_movie_embeddings() -> None:
    """
    One-time idempotent backfill populating `movies.embedding` via OpenAI.

    Queries all movies where `embedding IS NULL` and have a poster (we
    don't recommend art-less rows), batches them to the embeddings API,
    and commits each batch. Re-runnable: only touches rows still missing
    embeddings, so it resumes cleanly after an interruption.
    """
    from sqlalchemy.orm import selectinload

    with SessionLocal() as session:
        targets = session.execute(
            select(Movie)
            .where(Movie.embedding.is_(None))
            .where(Movie.poster_path.is_not(None))
            .options(selectinload(Movie.genres))
            .order_by(Movie.id.asc())
        ).scalars().all()

    total = len(targets)
    if total == 0:
        print("All movies already have embeddings populated.")
        return

    print(
        f"Found {total} movies missing embeddings. "
        f"Batching {EMBED_BATCH_SIZE} at a time via OpenAI..."
    )

    updated = 0
    for batch in batches(list(targets), EMBED_BATCH_SIZE):
        texts = [movie_embedding_text(m) for m in batch]
        try:
            vectors = embed_texts(texts)
        except Exception as exc:
            print(f"[ERROR] Embedding batch failed, skipping: {exc}")
            continue

        with SessionLocal.begin() as session:
            for movie, vector in zip(batch, vectors):
                obj = session.get(Movie, movie.id)
                if obj is not None:
                    obj.embedding = vector
                    updated += 1

        print(f"Progress: {updated}/{total}")

    print(f"\nEmbeddings backfill complete. Updated {updated}/{total}.")


def run_discovery_import(
    year_start: int = 1996,
    year_end_exclusive: int = 2026,
    max_pages_per_year: int = 50,
) -> None:
    """Bulk TMDB discovery import across a year range.

    Defaults target ~30,000 movies: 30 complete years (1996-2025) ×
    50 pages/year × 20 movies/page. TMDB's popularity ranking means
    the first 50 pages are the top ~1000 popular English-language
    movies for each year.

    Idempotent — `upsert_movies` updates existing `tmdb_id` rows
    rather than duplicating them, so this is safe to re-run after
    an interruption.
    """
    raw_genres = fetch_movie_genres()
    normalized_genres = normalize_genres(raw_genres)

    with SessionLocal.begin() as session:
        local_genre_ids_by_tmdb_id = upsert_genres(
            session=session,
            genres=normalized_genres,
        )

    print(f"{len(normalized_genres)} genres processed")
    print(
        f"Ingesting years {year_start}-{year_end_exclusive - 1}, "
        f"up to {max_pages_per_year} pages (~{max_pages_per_year * 20} movies) each"
    )

    total_processed = 0
    for year in range(year_start, year_end_exclusive):
        for response in fetch_movie_pages(
            year=year, max_pages=max_pages_per_year
        ):
            raw_movies = response.get("results", [])
            normalized_records = normalize_movies(raw_movies)

            movie_rows = [record["movie"] for record in normalized_records]
            movie_genres_by_tmdb_id = {
                record["movie"]["tmdb_id"]: record["genre_ids"]
                for record in normalized_records
            }

            with SessionLocal.begin() as session:
                local_movie_ids_by_tmdb_id = upsert_movies(
                    session=session,
                    movies=movie_rows,
                )
                replace_movie_genres(
                    session=session,
                    movie_genres_by_tmdb_id=movie_genres_by_tmdb_id,
                    local_movie_ids_by_tmdb_id=local_movie_ids_by_tmdb_id,
                    local_genre_ids_by_tmdb_id=local_genre_ids_by_tmdb_id,
                )

            total_processed += len(movie_rows)
            print(
                f"Year {year} | Page {response['page']}: "
                f"{len(movie_rows)} movies processed"
            )

    print(f"\nTotal movies processed: {total_processed}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="STARK TMDB ingestion & backfill CLI"
    )
    parser.add_argument(
        "--backfill-posters",
        action="store_true",
        help="Populate poster_path from TMDB for movies missing artwork.",
    )
    parser.add_argument(
        "--backfill-embeddings",
        action="store_true",
        help="Populate movies.embedding via OpenAI (one-time, ~$0.10 at 7k rows).",
    )
    args = parser.parse_args()

    # Only needed for paths that call TMDB. Embedding backfill uses
    # Gemini, not TMDB, but configuring here is harmless and keeps the
    # branching simple.
    _configure_tmdb()

    if args.backfill_posters:
        backfill_movie_posters()
    elif args.backfill_embeddings:
        backfill_movie_embeddings()
    else:
        run_discovery_import()
