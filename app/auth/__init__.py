"""
Auth building blocks: password hashing, server-side sessions, FastAPI deps.

Consumers should import from the submodules, not from this package directly,
so grep reveals the full call path (`app.auth.sessions.create_session`
rather than `app.auth.create_session`). See ADR-008 for the shape of the
design.
"""
