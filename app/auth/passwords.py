"""
Password hashing — a thin wrapper over pwdlib so the rest of the codebase
never touches hash internals.

We deliberately keep this file tiny. All params come from
`PasswordHash.recommended()`, which currently resolves to Argon2id with
OWASP-aligned defaults. If we ever need to tune params (slower CPU on
Vercel, breach of upstream recommendations) the change lives here only.
"""

from pwdlib import PasswordHash

# One shared hasher — thread-safe, no per-call config, no state.
_HASHER = PasswordHash.recommended()


# Argon2 is intentionally slow on large inputs. Capping length here means a
# "password" of 10 MB (a DoS attempt) is rejected before `hash()` runs.
# 128 chars is well above any realistic passphrase; NIST SP 800-63B's
# recommended maximum is 64+ with "no upper bound but server-practical".
MAX_PASSWORD_LENGTH = 128
MIN_PASSWORD_LENGTH = 8


class PasswordTooShort(ValueError):
    """Raised by `hash_password` when the caller passed fewer than 8 chars."""


class PasswordTooLong(ValueError):
    """Raised by `hash_password` when the caller passed more than 128 chars."""


def hash_password(password: str) -> str:
    """
    Hash `password` for storage in `users.password_hash`.

    Length is enforced here (not in the Pydantic schema) so every write path
    — signup, future password reset, future admin-set — gets the same check
    without relying on a schema layer that could be bypassed.
    """
    if len(password) < MIN_PASSWORD_LENGTH:
        raise PasswordTooShort(
            f"Password must be at least {MIN_PASSWORD_LENGTH} characters."
        )
    if len(password) > MAX_PASSWORD_LENGTH:
        raise PasswordTooLong(
            f"Password must be at most {MAX_PASSWORD_LENGTH} characters."
        )
    return _HASHER.hash(password)


def verify_password(password: str, stored_hash: str) -> bool:
    """
    Verify `password` against `stored_hash`. Returns False on any failure
    (including malformed hashes) so a corrupted row surfaces as "wrong
    password" rather than a 500. We swallow pwdlib's exceptions here because
    the caller — login — treats "bad hash" and "wrong password" identically.
    """
    # Reject oversize input before hitting Argon2. Verify does less work than
    # hash, but a 10MB verify is still cheap-DoS material.
    if len(password) > MAX_PASSWORD_LENGTH:
        return False
    try:
        return _HASHER.verify(password, stored_hash)
    except Exception:
        return False
