"""
SQLAlchemy 2.0 ORM models for the STARK movie catalog and Glicko-2 ranking engine.

Tables:
- users: Registered user accounts with cryptographic password hashes.
- movies: Master TMDB film catalog with poster artwork paths.
- genres & movie_genres: Normalized TMDB genre taxonomy and many-to-many join table.
- user_movies: Per-user watched catalogue storing live Glicko-2 state (r, RD, sigma)
  and conservative leaderboard scores (r - 2 * RD).
- glicko_matches: Immutable append-only audit log of pairwise comparisons with full
  pre-match and post-match Glicko-2 parameter snapshots.
"""

from datetime import date, datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    desc,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

# Dimensionality of OpenAI's `text-embedding-3-small` model. Changing this
# requires a migration AND a full re-embed of the catalogue — see ADR-006.
EMBEDDING_DIM = 1536


class Base(DeclarativeBase):
    """Shared declarative base for all ORM models and Alembic metadata inspection."""
    pass


class User(Base):
    """Registered application user."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_name: Mapped[str] = mapped_column(
        String(30),
        unique=True,
        nullable=False,
    )
    email: Mapped[str] = mapped_column(
        String(254),
        unique=True,
        nullable=False,
    )
    password_hash: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )
    # Soft-disable flag so an account can be locked without a schema change.
    # Login and session validation both reject users where this is false.
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        default=True,
        server_default="TRUE",
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        nullable=False,
    )

    catalogue_entries: Mapped[list["UserMovie"]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
    )
    sessions: Mapped[list["Session"]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
    )


class Movie(Base):
    """Master movie record imported from The Movie Database (TMDB)."""

    __tablename__ = "movies"
    __table_args__ = (
        UniqueConstraint(
            "tmdb_id",
            name="uq_movies_tmdb_id",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tmdb_id: Mapped[int] = mapped_column(nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    release_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    overview: Mapped[str | None] = mapped_column(Text, nullable=True)
    poster_path: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # TMDB popularity score snapshotted at ingest time. Nullable so
    # pre-popularity rows don't require a backfill before the catalogue
    # can render; sort uses NULLS LAST so they land at the end.
    popularity: Mapped[float | None] = mapped_column(Float, nullable=True)
    # Semantic embedding over `title + overview + genre names`.
    # Populated by `python api.py --backfill-embeddings`; nullable so the
    # catalogue stays queryable before the backfill runs. See ADR-006.
    embedding: Mapped[list[float] | None] = mapped_column(
        Vector(EMBEDDING_DIM),
        nullable=True,
    )

    # Read-only relationship for single-query eager loading via selectinload(Movie.genres)
    genres: Mapped[list["Genre"]] = relationship(
        secondary="movie_genres",
        viewonly=True,
        order_by="Genre.name",
    )


class Genre(Base):
    """Canonical TMDB genre lookup table."""

    __tablename__ = "genres"

    id: Mapped[int] = mapped_column(primary_key=True)
    tmdb_id: Mapped[int] = mapped_column(unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)


class MovieGenre(Base):
    """Many-to-many association table linking movies to genres."""

    __tablename__ = "movie_genres"

    movie_id: Mapped[int] = mapped_column(
        ForeignKey("movies.id", ondelete="CASCADE"),
        primary_key=True,
    )
    genre_id: Mapped[int] = mapped_column(
        ForeignKey("genres.id", ondelete="CASCADE"),
        primary_key=True,
    )


class UserMovie(Base):
    """
    Personal watched catalogue entry and live Glicko-2 state for a (user, movie) pair.

    Glicko-2 Defaults:
    - rating (r): 1500.0
    - rating_deviation (RD): 350.0
    - volatility (sigma): 0.06
    - conservative_score: r - 2 * RD = 800.0
    """

    __tablename__ = "user_movies"
    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "movie_id",
            name="uq_user_movies_user_movie",
        ),
        CheckConstraint(
            "rating_deviation > 0",
            name="ck_user_movies_rd_positive",
        ),
        CheckConstraint(
            "volatility > 0",
            name="ck_user_movies_volatility_positive",
        ),
        CheckConstraint(
            "matches_played >= 0 AND wins >= 0 AND losses >= 0 AND draws >= 0",
            name="ck_user_movies_counts_nonnegative",
        ),
        # Supports fast personal leaderboard queries ordered by conservative_score DESC
        Index(
            "ix_user_movies_user_conservative_score",
            "user_id",
            desc("conservative_score"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    movie_id: Mapped[int] = mapped_column(
        ForeignKey("movies.id", ondelete="CASCADE"),
        nullable=False,
    )

    # Three-parameter Glicko-2 state
    rating: Mapped[float] = mapped_column(
        Float,
        default=1500.0,
        server_default="1500.0",
        nullable=False,
    )
    rating_deviation: Mapped[float] = mapped_column(
        Float,
        default=350.0,
        server_default="350.0",
        nullable=False,
    )
    volatility: Mapped[float] = mapped_column(
        Float,
        default=0.06,
        server_default="0.06",
        nullable=False,
    )
    # Lower ~95% credible bound (r - 2 * RD) used for conservative leaderboard ranking
    conservative_score: Mapped[float] = mapped_column(
        Float,
        default=800.0,
        server_default="800.0",
        nullable=False,
    )

    # Match counters
    matches_played: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )
    wins: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )
    losses: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )
    draws: Mapped[int] = mapped_column(
        Integer,
        default=0,
        server_default="0",
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        nullable=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    user: Mapped["User"] = relationship(back_populates="catalogue_entries")
    movie: Mapped["Movie"] = relationship()


class GlickoMatch(Base):
    """
    Append-only log of pairwise user movie comparisons.

    Stores full pre-match and post-match Glicko-2 snapshots for both contenders
    to support one-step undo, auditability, and offline parameter replay.
    """

    __tablename__ = "glicko_matches"
    __table_args__ = (
        CheckConstraint(
            "outcome IN ('a', 'b', 'draw')",
            name="ck_glicko_matches_outcome",
        ),
        CheckConstraint(
            "movie_a_id != movie_b_id",
            name="ck_glicko_matches_distinct_movies",
        ),
        Index(
            "ix_glicko_matches_user_created",
            "user_id",
            desc("created_at"),
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    movie_a_id: Mapped[int] = mapped_column(
        ForeignKey("movies.id", ondelete="CASCADE"),
        nullable=False,
    )
    movie_b_id: Mapped[int] = mapped_column(
        ForeignKey("movies.id", ondelete="CASCADE"),
        nullable=False,
    )
    # 'a' = movie_a won, 'b' = movie_b won, 'draw' = tie (0.5 each)
    outcome: Mapped[str] = mapped_column(String(10), nullable=False)

    # Pre-match & post-match Glicko-2 snapshots for movie_a
    movie_a_rating_before: Mapped[float] = mapped_column(Float, nullable=False)
    movie_a_rd_before: Mapped[float] = mapped_column(Float, nullable=False)
    movie_a_volatility_before: Mapped[float] = mapped_column(Float, nullable=False)
    movie_a_rating_after: Mapped[float] = mapped_column(Float, nullable=False)
    movie_a_rd_after: Mapped[float] = mapped_column(Float, nullable=False)
    movie_a_volatility_after: Mapped[float] = mapped_column(Float, nullable=False)

    # Pre-match & post-match Glicko-2 snapshots for movie_b
    movie_b_rating_before: Mapped[float] = mapped_column(Float, nullable=False)
    movie_b_rd_before: Mapped[float] = mapped_column(Float, nullable=False)
    movie_b_volatility_before: Mapped[float] = mapped_column(Float, nullable=False)
    movie_b_rating_after: Mapped[float] = mapped_column(Float, nullable=False)
    movie_b_rd_after: Mapped[float] = mapped_column(Float, nullable=False)
    movie_b_volatility_after: Mapped[float] = mapped_column(Float, nullable=False)

    # Optional identifier grouping comparisons into a 5-match sprint or rating batch
    sprint_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        nullable=False,
    )

    user: Mapped["User"] = relationship()
    movie_a: Mapped["Movie"] = relationship(foreign_keys=[movie_a_id])
    movie_b: Mapped["Movie"] = relationship(foreign_keys=[movie_b_id])


class Session(Base):
    """
    Server-side session row. The raw token lives only in the user's cookie;
    this row stores SHA-256(token) so a DB compromise can't be replayed as
    a valid session (see ADR-008). Lookup is `token_hash -> session -> user`.
    """

    __tablename__ = "sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    token_hash: Mapped[str] = mapped_column(
        String(64),
        unique=True,
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        nullable=False,
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
    )
    # Explicit logout / admin revoke. Kept distinct from `expires_at` so a
    # future cleanup job can prune revoked sessions sooner than natural expiry.
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True,
    )

    user: Mapped["User"] = relationship(back_populates="sessions")
