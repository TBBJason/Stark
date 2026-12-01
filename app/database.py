"""
Database connection and session factory configuration for Neon PostgreSQL.

Architecture:
- Runtime application sessions use `DATABASE_URL` (Neon's `-pooler` PgBouncer endpoint)
  with strict, minimal pool limits (`pool_size=1`, `max_overflow=2`) tailored for
  stateless serverless compute (Vercel) and `pool_pre_ping=True` to recover cleanly
  when Neon wakes from idle suspension.
- Schema migrations (Alembic) read `DATABASE_URL_DIRECT` (Neon's unpooled endpoint)
  so DDL statements and advisory locks bypass PgBouncer transaction pooling.
  `DIRECT_URL` is accepted as an alias for compatibility.
"""

import os

from dotenv import load_dotenv
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

load_dotenv()


def _normalize_postgres_url(url: str) -> str:
    """Ensure SQLAlchemy receives a `postgresql://` scheme rather than legacy `postgres://`."""
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql://", 1)
    return url


RAW_DATABASE_URL = os.getenv("DATABASE_URL")
if not RAW_DATABASE_URL:
    raise ValueError("DATABASE_URL not found in environment variables.")

DATABASE_URL = _normalize_postgres_url(RAW_DATABASE_URL)

# Unpooled URL used by Alembic. Prefer DATABASE_URL_DIRECT (project convention),
# accept DIRECT_URL as an alias, and fall back to DATABASE_URL for local setups
# that only define a single connection string.
RAW_DIRECT_URL = (
    os.getenv("DATABASE_URL_DIRECT")
    or os.getenv("DIRECT_URL")
    or RAW_DATABASE_URL
)
DATABASE_URL_DIRECT = _normalize_postgres_url(RAW_DIRECT_URL)
# Backwards-compatible alias for any caller importing `DIRECT_URL`.
DIRECT_URL = DATABASE_URL_DIRECT

# Runtime SQLAlchemy engine optimized for Neon PgBouncer + serverless functions.
engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,   # Lightweight ping before checkout detects stale Neon sockets
    pool_size=1,          # Keep baseline persistent connections minimal per worker
    max_overflow=2,       # Allow up to 2 burst connections (max 3 total per worker)
    pool_recycle=300,     # Recycle connections every 5 min before upstream idle timeouts
    echo=os.getenv("SQL_ECHO", "false").lower() == "true",
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    expire_on_commit=False,
)
