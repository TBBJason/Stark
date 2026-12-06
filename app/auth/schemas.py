"""
Pydantic schemas for auth endpoints.

Length and format rules live here *and* in `app.auth.passwords` — the
schema catches bad input before it reaches the handler, the password
module enforces the same rules at every write path (so a future admin
tool can't skip them).
"""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


# ASCII letters, digits, underscore, dash. Enforced case-insensitively; we
# lowercase at insert time so `JaneDoe` and `janedoe` resolve to one row.
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_-]{3,30}$")


class SignupIn(BaseModel):
    """
    Signup payload. `user_name` is the display handle; `email` is the
    stable identity we log in with.
    """

    email: EmailStr
    user_name: str = Field(min_length=3, max_length=30)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("user_name")
    @classmethod
    def _username_format(cls, value: str) -> str:
        if not _USERNAME_RE.match(value):
            raise ValueError(
                "user_name must be 3–30 characters, letters/digits/_/- only."
            )
        return value


class LoginIn(BaseModel):
    """Login payload. Email only — see ADR-008."""

    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserOut(BaseModel):
    """
    Public view of a user. Never includes `password_hash`. Used by
    `GET /api/auth/me` and the signup/login responses so the frontend can
    paint the signed-in state without an extra round-trip.
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    user_name: str
