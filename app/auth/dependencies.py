"""
FastAPI dependencies for reading the current user from the session cookie.

Two flavours:
- `get_current_user` — required auth; 401 if no valid session.
- `get_optional_user` — same lookup, but returns None instead of raising.
  Use for endpoints that personalise when signed in but still work for
  guests.
"""

from __future__ import annotations

from fastapi import Cookie, Depends, HTTPException, status
from sqlalchemy.orm import Session as DbSession

from app.auth.sessions import COOKIE_NAME, resolve_session
from app.deps import get_db
from app.models import User


def get_current_user(
    db: DbSession = Depends(get_db),
    stark_session: str | None = Cookie(default=None, alias=COOKIE_NAME),
) -> User:
    """
    Read the session cookie, resolve to a User, raise 401 on any failure.

    401 (not 403) because the client is expected to redirect to login; we
    deliberately don't distinguish "no cookie" from "expired cookie" in
    the status code.
    """
    if not stark_session:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated.",
        )
    user = resolve_session(db, raw_token=stark_session)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session.",
        )
    return user


def get_optional_user(
    db: DbSession = Depends(get_db),
    stark_session: str | None = Cookie(default=None, alias=COOKIE_NAME),
) -> User | None:
    """Return the signed-in User or None. Never raises."""
    if not stark_session:
        return None
    return resolve_session(db, raw_token=stark_session)
