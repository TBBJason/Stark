"""
Auth endpoints: signup, login, logout, me.

Design notes (see ADR-008):
- Email is the login identity; `user_name` is a mutable display handle.
- Email and user_name are both stored lowercased so uniqueness is
  case-insensitive without a CITEXT column or a lower() index.
- Login errors never distinguish "email not found" from "wrong password"
  — same message, same status — so the endpoint can't be used as an
  email-enumeration oracle.
- The session cookie is httpOnly, SameSite=Lax, and Secure in prod. Same
  origin in dev (via Vite proxy) and prod (Vercel routes `/api/*` to the
  same deployment) means we don't need a separate CSRF token.
"""

from __future__ import annotations

import os

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from app.auth.dependencies import get_current_user
from app.auth.passwords import (
    PasswordTooLong,
    PasswordTooShort,
    hash_password,
    verify_password,
)
from app.auth.schemas import LoginIn, SignupIn, UserOut
from app.auth.sessions import (
    COOKIE_NAME,
    SESSION_LIFETIME,
    create_session,
    revoke_session,
)
from app.deps import get_db
from app.models import User

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _cookie_is_secure() -> bool:
    """
    Secure=True in production, False in local dev so the cookie works on
    `http://localhost:5173`. Toggled by presence of `VERCEL` (Vercel sets
    this on every build and runtime) or an explicit `STARK_SECURE_COOKIES`.
    """
    if os.getenv("STARK_SECURE_COOKIES", "").lower() in {"1", "true", "yes"}:
        return True
    return bool(os.getenv("VERCEL"))


def _set_session_cookie(response: Response, raw_token: str) -> None:
    """Apply the session cookie with the right flags for the environment."""
    response.set_cookie(
        key=COOKIE_NAME,
        value=raw_token,
        max_age=int(SESSION_LIFETIME.total_seconds()),
        httponly=True,
        secure=_cookie_is_secure(),
        samesite="lax",
        path="/",
    )


def _clear_session_cookie(response: Response) -> None:
    """Delete the cookie on logout. Flags must match the ones used on set."""
    response.delete_cookie(
        key=COOKIE_NAME,
        httponly=True,
        secure=_cookie_is_secure(),
        samesite="lax",
        path="/",
    )


@router.post("/signup", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def signup(
    payload: SignupIn,
    response: Response,
    db: DbSession = Depends(get_db),
) -> UserOut:
    """
    Create a new user and start a session. Emails and usernames are
    normalised to lowercase so `JaneDoe@x` and `janedoe@x` collide.
    """
    email = payload.email.lower()
    user_name = payload.user_name.lower()

    # One query covers both uniqueness checks. We surface a single generic
    # 409 rather than telling the caller which field conflicted — makes
    # enumeration marginally harder and the client can't act on the detail
    # anyway.
    existing = db.execute(
        select(User.id).where(
            (User.email == email) | (User.user_name == user_name)
        )
    ).first()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email or username already in use.",
        )

    try:
        password_hash = hash_password(payload.password)
    except (PasswordTooShort, PasswordTooLong) as exc:
        # Shouldn't trigger — Pydantic enforces 8–128 — but if the schema
        # drift ever lets a shorter/longer value through, fail loudly.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    user = User(
        email=email,
        user_name=user_name,
        password_hash=password_hash,
    )
    db.add(user)
    db.flush()  # populate user.id

    raw_token = create_session(db, user=user)
    db.commit()

    _set_session_cookie(response, raw_token)
    return UserOut.model_validate(user)


@router.post("/login", response_model=UserOut)
def login(
    payload: LoginIn,
    response: Response,
    db: DbSession = Depends(get_db),
) -> UserOut:
    """
    Verify credentials and start a session. Timing of the response is kept
    roughly uniform between "no user" and "bad password" by always running
    the Argon2 verify — on miss, we verify against a dummy hash so an
    attacker can't distinguish the two paths by response time.
    """
    email = payload.email.lower()
    user = db.execute(
        select(User).where(User.email == email)
    ).scalar_one_or_none()

    if user is None:
        # Verify against a known-bad hash so this path takes ~Argon2 time
        # too. `verify_password` returns False on any failure, including
        # malformed hashes, so this is safe.
        verify_password(payload.password, "$argon2id$v=19$m=65536,t=3,p=4$x$x")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if not user.is_active:
        # Reveal account-disabled state only after successful password
        # check so a stranger can't probe for which emails are banned.
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is disabled.",
        )

    raw_token = create_session(db, user=user)
    db.commit()

    _set_session_cookie(response, raw_token)
    return UserOut.model_validate(user)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    response: Response,
    db: DbSession = Depends(get_db),
    stark_session: str | None = Cookie(default=None, alias=COOKIE_NAME),
) -> Response:
    """
    Revoke the current session (if any) and clear the cookie. Idempotent:
    a logout without a cookie still returns 204.
    """
    if stark_session:
        revoke_session(db, raw_token=stark_session)
        db.commit()
    _clear_session_cookie(response)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/me", response_model=UserOut)
def me(current_user: User = Depends(get_current_user)) -> UserOut:
    """Return the signed-in user, or 401 if the session is missing/invalid."""
    return UserOut.model_validate(current_user)
