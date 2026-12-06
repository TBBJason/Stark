"""
Gemini embeddings client for STARK.

One place to pick the model, build the input text, batch the API calls, and
split document-side vs query-side embeddings (Gemini uses asymmetric task
types which measurably improves retrieval quality — see ADR-007).

Used by `api.py --backfill-embeddings` for the one-time catalogue pass and
by the retrieval path at request time to embed free-text queries.
"""

from __future__ import annotations

import os
import re
import time
from typing import Iterable

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from app.models import EMBEDDING_DIM, Movie

# Free-tier embed_content limit is 100 requests/minute. Space batches at
# ~0.65s so we land comfortably below ~95 rpm and don't burst over.
MIN_SECONDS_BETWEEN_REQUESTS = 0.65
MAX_RETRIES_PER_BATCH = 5
# Hard cap on any single sleep between retries. Prevents a daily-quota 429
# (which asks to retry in ~24h) from pretending to be a per-minute wait.
MAX_RETRY_DELAY_SECONDS = 120.0

_LAST_REQUEST_AT = 0.0


def _wait_for_slot() -> None:
    """Throttle outgoing requests to stay under the free-tier RPM ceiling."""
    global _LAST_REQUEST_AT
    elapsed = time.monotonic() - _LAST_REQUEST_AT
    if elapsed < MIN_SECONDS_BETWEEN_REQUESTS:
        time.sleep(MIN_SECONDS_BETWEEN_REQUESTS - elapsed)
    _LAST_REQUEST_AT = time.monotonic()


def _parse_retry_delay_seconds(exc: Exception) -> float:
    """Pull the server-advised retry delay out of a Gemini 429, if present.

    Capped at MAX_RETRY_DELAY_SECONDS so a daily-quota 429 (which asks for
    ~24h) fails the batch fast instead of silently hanging the backfill.
    The backfill is idempotent, so the right behaviour is to bail now and
    rerun after the quota window resets.
    """
    message = str(exc)
    match = re.search(r"retryDelay['\"]?\s*:\s*['\"]?(\d+(?:\.\d+)?)s", message)
    raw = float(match.group(1)) + 1.0 if match else 15.0
    return min(raw, MAX_RETRY_DELAY_SECONDS)

# `gemini-embedding-001` supports Matryoshka Representation Learning:
# requesting output_dimensionality=1536 returns a truncated-but-valid vector
# in the same space as the full 3072-dim output. This lets us keep the
# existing `vector(1536)` column and HNSW index without re-migrating.
EMBEDDING_MODEL = "gemini-embedding-001"

# Gemini caps batch size at 100 inputs per request on the embeddings endpoint.
EMBED_BATCH_SIZE = 100


def _client() -> genai.Client:
    """Build a fresh client. GEMINI_API_KEY (or GOOGLE_API_KEY) must be set.

    `timeout` is in MILLISECONDS per the google-genai SDK; without it the
    underlying httpx client has no deadline and a dropped response hangs
    forever (observed during the first backfill run).
    """
    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError(
            "GEMINI_API_KEY (or GOOGLE_API_KEY) is not set. Add it to .env "
            "before running the embeddings backfill or any route that "
            "embeds queries."
        )
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=60_000),
    )


def movie_embedding_text(movie: Movie) -> str:
    """
    Build the text we embed for a movie.

    Format: `title | release_year | genres | overview`.
    The year and genres are prepended so semantic search can pivot on them
    without extra filters. Trailing overview provides the long-form signal.
    """
    parts: list[str] = [movie.title]
    if movie.release_date is not None:
        parts.append(str(movie.release_date.year))
    if movie.genres:
        parts.append(", ".join(g.name for g in movie.genres))
    if movie.overview:
        parts.append(movie.overview)
    return " | ".join(parts)


def _embed(texts: list[str], task_type: str) -> list[list[float]]:
    """
    Embed a batch of texts with the given Gemini task type.

    task_type is one of:
      - RETRIEVAL_DOCUMENT: when we're storing the vector (catalogue backfill)
      - RETRIEVAL_QUERY:    when we're searching with the vector at runtime

    Handles the free-tier 100-rpm limit:
      - Paces calls via `_wait_for_slot` (~0.65s between requests).
      - On 429, honors the server's `retryDelay` and retries up to
        MAX_RETRIES_PER_BATCH times with exponential backoff on top.
    """
    if not texts:
        return []
    client = _client()
    last_exc: Exception | None = None

    for attempt in range(MAX_RETRIES_PER_BATCH):
        _wait_for_slot()
        try:
            response = client.models.embed_content(
                model=EMBEDDING_MODEL,
                contents=texts,
                config=types.EmbedContentConfig(
                    task_type=task_type,
                    output_dimensionality=EMBEDDING_DIM,
                ),
            )
            vectors = [list(e.values) for e in response.embeddings]
            for vec in vectors:
                if len(vec) != EMBEDDING_DIM:
                    raise RuntimeError(
                        f"Unexpected embedding dim {len(vec)} (expected "
                        f"{EMBEDDING_DIM}). Model: {EMBEDDING_MODEL}."
                    )
            return vectors
        except genai_errors.ClientError as exc:
            last_exc = exc
            # 429 is the only one worth retrying here; other 4xx (bad input,
            # auth, etc.) will just keep failing.
            if getattr(exc, "code", None) == 429:
                delay = _parse_retry_delay_seconds(exc) * (1.5 ** attempt)
                print(
                    f"[rate-limited] attempt {attempt + 1}/"
                    f"{MAX_RETRIES_PER_BATCH}, sleeping {delay:.1f}s"
                )
                time.sleep(delay)
                continue
            raise

    # Out of retries — surface the last error so the caller can skip the batch
    # and move on. The backfill is idempotent; a later run picks up NULL rows.
    raise RuntimeError(
        f"Embedding batch failed after {MAX_RETRIES_PER_BATCH} retries: "
        f"{last_exc}"
    )


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Catalogue-side embedding (RETRIEVAL_DOCUMENT)."""
    return _embed(texts, task_type="RETRIEVAL_DOCUMENT")


def embed_query(query: str) -> list[float]:
    """Single-text convenience for the REST and MCP query paths."""
    [vector] = _embed([query], task_type="RETRIEVAL_QUERY")
    return vector


def batches(items: list, size: int = EMBED_BATCH_SIZE) -> Iterable[list]:
    """Yield successive `size`-sized chunks of `items`."""
    for i in range(0, len(items), size):
        yield items[i : i + size]
