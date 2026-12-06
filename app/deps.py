"""
Cross-cutting FastAPI dependencies.

`get_db` lives here (not in `app.main`) so both route modules and
`app.auth.dependencies` can import it without creating a cycle through
`main`.
"""

from collections.abc import Generator

from sqlalchemy.orm import Session

from app.database import SessionLocal


def get_db() -> Generator[Session, None, None]:
    """
    Yield a SQLAlchemy session for one request. FastAPI re-enters the
    generator after the response is sent so the `finally` block runs and
    the session is returned to the pool.
    """
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
