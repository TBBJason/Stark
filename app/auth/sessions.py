"""
Server-side session lifecycle.

Model (see ADR-008):
- Client cookie carries a raw random token (`secrets.token_urlsafe(32)`).
- DB stores only SHA-256(token). A DB compromise cannot be replayed as a
  session cookie without a preimage attack on SHA-256.
- Lookup is `token_hash → session → user`, O(1) via the unique index on
  `sessions.token_hash`.
- Revocation = setting `revoked_at`. Expiry = `expires_at < now()`. Both
  are checked on every validation.
"""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.models import Session as SessionRow
from app.models import User

# 30 days. Long enough that a daily user won't notice; short enough that an
# idle cookie stops being useful. We don't do sliding expiry yet — simpler
# to reason about, and a user can always log in again.
SESSION_LIFETIME = timedelta(days=30)

# Cookie name used on both set and read sides. If this changes, existing
# sessions silently stop working — ship a migration note.
COOKIE_NAME = "stark_session"


def _hash_token(raw_token: str) -> str:
    """SHA-256 hex of the raw cookie token. Hex (not bytes) so the column
    stays a plain `varchar(64)` that `psql` can inspect."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def create_session(db: DbSession, *, user: User) -> str:
    """
    Create a new session for `user` and return the RAW token the caller
    should put in the cookie. The raw token is only ever seen here and in
    the cookie; the DB only stores its hash.

    Caller is responsible for the commit — we leave the transaction open so
    signup can wrap "insert user + create session" atomically.
    """
    raw_token = secrets.token_urlsafe(32)  # 256 bits of entropy, URL-safe
    now = datetime.utcnow()
    row = SessionRow(
        user_id=user.id,
        token_hash=_hash_token(raw_token),
        created_at=now,
        expires_at=now + SESSION_LIFETIME,
    )
    db.add(row)
    db.flush()  # populate row.id without committing
    return raw_token


def resolve_session(db: DbSession, *, raw_token: str) -> User | None:
    """
    Validate a cookie token and return the owning `User`, or None if the
    token is unknown, expired, revoked, or the user has been deactivated.

    One query via JOIN — the hot path on every auth'd request.
    """
    token_hash = _hash_token(raw_token)
    now = datetime.utcnow()
    stmt = (
        select(User)
        .join(SessionRow, SessionRow.user_id == User.id)
        .where(SessionRow.token_hash == token_hash)
        .where(SessionRow.revoked_at.is_(None))
        .where(SessionRow.expires_at > now)
        .where(User.is_active.is_(True))
    )
    return db.execute(stmt).scalar_one_or_none()


def revoke_session(db: DbSession, *, raw_token: str) -> bool:
    """
    Mark the session identified by `raw_token` as revoked. Returns True if
    a row was updated, False if the token was unknown (idempotent logout).

    Caller is responsible for the commit.
    """
    token_hash = _hash_token(raw_token)
    row = db.execute(
        select(SessionRow)
        .where(SessionRow.token_hash == token_hash)
        .where(SessionRow.revoked_at.is_(None))
    ).scalar_one_or_none()
    if row is None:
        return False
    row.revoked_at = datetime.utcnow()
    return True
