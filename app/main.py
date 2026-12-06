"""
FastAPI application entry point.

Exposed as `app` and re-exported from the repo-root `api.py` for Vercel,
which routes `/api/*` -> `api:app` per `vercel.json`.

Local development:
    uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

Guest matchups (M1): the first endpoint, intentionally unauthenticated, so
a visitor can rank a few random pairs before signing up.
"""

from fastapi import Depends, FastAPI, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.dependencies import get_current_user
from app.auth.routes import router as auth_router
from app.deps import get_db
from app.glicko2 import conservative_score
from app.models import Movie, User, UserMovie
from app.repositories.matchups import (
    fetch_showcase_pool,
    fetch_two_random_movies,
)
from app.repositories.retrieval import (
    embedded_movie_count,
    find_similar_to_movie,
    search_by_query_text,
    search_by_vector,
    taste_vector_for_user,
    user_rated_count,
)
from app.repositories.catalogue import (
    add_to_catalogue,
    fetch_catalogue_page,
    list_genres,
    movie_exists,
    remove_from_catalogue,
)
from app.repositories.user_matches import (
    AppliedMatch,
    NoEligiblePair,
    apply_match_result,
    fetch_leaderboard,
    fetch_user_matchup,
)
from app.schemas import (
    CatalogueMovieOut,
    CataloguePageOut,
    CatalogueToggleOut,
    GenreOut,
    LeaderboardRowOut,
    MatchSideResult,
    MatchSubmitIn,
    MatchSubmitOut,
    MatchupOut,
    MovieOut,
    RatingSnapshot,
    RecommendationsOut,
    SearchOut,
)

app = FastAPI(title="STARK", version="0.1.0")
app.include_router(auth_router)


def _movie_to_out(movie: Movie) -> MovieOut:
    """
    Shape one Movie ORM row into the MovieOut response schema.

    Why not just `MovieOut.model_validate(movie)`? Two reasons:
    - The frontend wants `release_year` (int) but the DB stores
      `release_date` (date), so we extract the year here.
    - `genres` on the ORM is a list of Genre objects; the frontend wants a
      flat list of genre name strings.
    """
    return MovieOut(
        id=movie.id,
        title=movie.title,
        release_year=movie.release_date.year if movie.release_date else None,
        overview=movie.overview,
        poster_path=movie.poster_path,
        genres=[g.name for g in movie.genres],
    )


@app.get("/api/genres", response_model=list[GenreOut])
def get_genres(db: Session = Depends(get_db)) -> list[GenreOut]:
    """
    List all TMDB genres, alphabetical. Public: the taxonomy isn't
    user-specific and the frontend hits this before login to populate
    its filter UI.
    """
    return [GenreOut.model_validate(g) for g in list_genres(db)]


@app.get("/api/movies", response_model=CataloguePageOut)
def get_movies(
    page: int = 1,
    page_size: int = 20,
    q: str | None = None,
    genre: int | None = None,
    status: str = "all",
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CataloguePageOut:
    """
    Paginated catalogue list from the signed-in user's perspective.

    Query params match what `fetchMovies` in App.jsx already sends:
    `page`, `page_size`, `q` (title substring), `genre` (STARK genre id),
    `status` ("all" | "watched" | "unwatched").
    """
    try:
        result = fetch_catalogue_page(
            db,
            user_id=current_user.id,
            page=page,
            page_size=page_size,
            query=q,
            genre_id=genre,
            status=status,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    return CataloguePageOut(
        items=[
            CatalogueMovieOut(
                id=movie.id,
                title=movie.title,
                release_year=(
                    movie.release_date.year if movie.release_date else None
                ),
                overview=movie.overview,
                poster_path=movie.poster_path,
                genres=[g.name for g in movie.genres],
                is_watched=is_watched,
            )
            for movie, is_watched in result.items
        ],
        total=result.total,
        total_pages=result.total_pages,
        watched_count=result.watched_count,
    )


@app.post(
    "/api/catalogue/{movie_id}",
    response_model=CatalogueToggleOut,
)
def add_movie_to_catalogue(
    movie_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CatalogueToggleOut:
    """
    Add a movie to the signed-in user's catalogue. Idempotent — a
    repeat POST returns 200 with the current state.

    404 if the movie_id doesn't exist. Validation happens before any
    write so a bogus id can't leave half-state behind.
    """
    if not movie_exists(db, movie_id=movie_id):
        raise HTTPException(status_code=404, detail="Movie not found.")

    _created, watched_count = add_to_catalogue(
        db, user_id=current_user.id, movie_id=movie_id
    )
    db.commit()
    return CatalogueToggleOut(
        movie_id=movie_id,
        is_watched=True,
        watched_count=watched_count,
    )


@app.delete(
    "/api/catalogue/{movie_id}",
    response_model=CatalogueToggleOut,
)
def remove_movie_from_catalogue(
    movie_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> CatalogueToggleOut:
    """
    Remove a movie from the catalogue. Idempotent — removing something
    that wasn't there still returns 200 with the current state.

    Note: the audit rows in `glicko_matches` for prior picks on this
    movie are NOT deleted. If the user re-adds later, rating state starts
    fresh but the history remains. See catalogue repo docstring.
    """
    _deleted, watched_count = remove_from_catalogue(
        db, user_id=current_user.id, movie_id=movie_id
    )
    db.commit()
    return CatalogueToggleOut(
        movie_id=movie_id,
        is_watched=False,
        watched_count=watched_count,
    )


@app.get("/api/matchup/random", response_model=MatchupOut)
def get_random_matchup(db: Session = Depends(get_db)) -> MatchupOut:
    """
    Return two random movies from the full catalogue (no auth required).

    Used by the guest ranking flow on the landing page. Each call is
    stateless; the frontend tracks ratings client-side in localStorage.
    """
    movies = fetch_two_random_movies(db)
    if len(movies) < 2:
        raise HTTPException(
            status_code=503,
            detail="Catalogue has fewer than two eligible movies.",
        )
    return MatchupOut(
        movie_a=_movie_to_out(movies[0]),
        movie_b=_movie_to_out(movies[1]),
    )


def _applied_to_response(
    result: AppliedMatch,
    *,
    movie_a_id: int,
    movie_b_id: int,
) -> MatchSubmitOut:
    """Flatten the Glicko-2 snapshots into the shape the frontend wants."""
    return MatchSubmitOut(
        movie_a=MatchSideResult(
            movie_id=movie_a_id,
            before=RatingSnapshot(
                rating=result.movie_a_before.rating,
                rd=result.movie_a_before.rd,
                volatility=result.movie_a_before.volatility,
                conservative_score=conservative_score(result.movie_a_before),
            ),
            after=RatingSnapshot(
                rating=result.movie_a_after.rating,
                rd=result.movie_a_after.rd,
                volatility=result.movie_a_after.volatility,
                conservative_score=conservative_score(result.movie_a_after),
            ),
        ),
        movie_b=MatchSideResult(
            movie_id=movie_b_id,
            before=RatingSnapshot(
                rating=result.movie_b_before.rating,
                rd=result.movie_b_before.rd,
                volatility=result.movie_b_before.volatility,
                conservative_score=conservative_score(result.movie_b_before),
            ),
            after=RatingSnapshot(
                rating=result.movie_b_after.rating,
                rd=result.movie_b_after.rd,
                volatility=result.movie_b_after.volatility,
                conservative_score=conservative_score(result.movie_b_after),
            ),
        ),
    )


@app.get("/api/matchup", response_model=MatchupOut)
def get_matchup(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MatchupOut:
    """
    Signed-in matchup. Returns two movies from the user's catalogue
    (their `user_movies` rows) to rank.

    503 with a specific detail when fewer than two eligible catalogue
    entries exist — the frontend surfaces this as "add some films first"
    and routes the user to the Catalogue tab.
    """
    try:
        sides = fetch_user_matchup(db, user_id=current_user.id)
    except NoEligiblePair:
        raise HTTPException(
            status_code=503,
            detail=(
                "No more comparisons for now — pairs reset 72 hours after "
                "you rate them. View your leaderboard below."
            ),
        )
    if sides is None:
        raise HTTPException(
            status_code=503,
            detail=(
                "Add at least two films to your catalogue before ranking."
            ),
        )
    return MatchupOut(
        movie_a=_movie_to_out(sides.movie_a),
        movie_b=_movie_to_out(sides.movie_b),
    )


@app.get("/api/leaderboard", response_model=list[LeaderboardRowOut])
def get_leaderboard(
    limit: int = 100,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[LeaderboardRowOut]:
    """
    The signed-in user's catalogue ordered by Glicko-2 conservative
    score (r - 2·RD). Returns the Rank tab's "Favourites" table.

    Rows include per-user rating state (rating, RD, volatility, counts)
    on top of the standard MovieOut fields. `limit` is clamped to 1-200.
    """
    limit = max(1, min(limit, 200))
    rows = fetch_leaderboard(db, user_id=current_user.id, limit=limit)
    return [
        LeaderboardRowOut(
            id=movie.id,
            title=movie.title,
            release_year=(
                movie.release_date.year if movie.release_date else None
            ),
            overview=movie.overview,
            poster_path=movie.poster_path,
            genres=[g.name for g in movie.genres],
            rating=um.rating,
            rd=um.rating_deviation,
            volatility=um.volatility,
            conservative_score=um.conservative_score,
            matches_played=um.matches_played,
            wins=um.wins,
            losses=um.losses,
            draws=um.draws,
        )
        for movie, um in rows
    ]


@app.post("/api/matchup/submit", response_model=MatchSubmitOut)
def submit_matchup(
    payload: MatchSubmitIn,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> MatchSubmitOut:
    """
    Record a match result and return the pre/post ratings for both sides.

    All DB work happens in one transaction: creating missing `user_movies`
    rows at defaults, updating both sides' Glicko-2 state, and appending
    the immutable `glicko_matches` audit row. A failure anywhere rolls
    everything back so the user's leaderboard never half-updates.
    """
    # Guard against the one case Pydantic's enum doesn't cover.
    if payload.movie_a_id == payload.movie_b_id:
        raise HTTPException(
            status_code=400,
            detail="movie_a_id and movie_b_id must be distinct.",
        )
    # Validate both movies exist before we touch anything. One query, one
    # 404, no partial writes.
    found_ids = set(
        db.execute(
            select(Movie.id).where(
                Movie.id.in_([payload.movie_a_id, payload.movie_b_id])
            )
        ).scalars().all()
    )
    if {payload.movie_a_id, payload.movie_b_id} - found_ids:
        raise HTTPException(status_code=404, detail="Movie not found.")

    try:
        result = apply_match_result(
            db,
            user_id=current_user.id,
            movie_a_id=payload.movie_a_id,
            movie_b_id=payload.movie_b_id,
            outcome=payload.outcome,
        )
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    db.commit()

    return _applied_to_response(
        result,
        movie_a_id=payload.movie_a_id,
        movie_b_id=payload.movie_b_id,
    )


@app.get("/api/matchup/showcase", response_model=list[MovieOut])
def get_showcase_pool(db: Session = Depends(get_db)) -> list[MovieOut]:
    """
    Curated pool for the guest "Try it" flow: one popular movie per year
    for the last 20 full years.

    The frontend fetches this once on entering the guest view and pairs
    from the pool client-side, so clicks don't round-trip to the backend.
    """
    movies = fetch_showcase_pool(db, year_count=20)
    return [_movie_to_out(m) for m in movies]


@app.get("/api/movies/{movie_id}/similar", response_model=list[MovieOut])
def get_similar_movies(
    movie_id: int,
    limit: int = 20,
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
) -> list[MovieOut]:
    """
    Nearest-neighbour movies to a seed, by embedding cosine distance.

    Auth required: semantic search is a signed-in feature. Used by
    "similar to this" cards in the frontend and by the MCP `find_similar`
    tool (same repository function, per ADR-006).
    503 if the seed has no embedding yet (backfill hasn't run).
    """
    limit = max(1, min(limit, 50))
    neighbours = find_similar_to_movie(db, movie_id=movie_id, limit=limit)
    if not neighbours:
        # Distinguish "seed unknown" from "seed has no embedding yet".
        seed = db.get(Movie, movie_id)
        if seed is None:
            raise HTTPException(status_code=404, detail="Movie not found.")
        if seed.embedding is None:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Seed movie has no embedding yet. Run "
                    "`python api.py --backfill-embeddings` first."
                ),
            )
    return [_movie_to_out(m) for m in neighbours]


@app.get("/api/recommendations", response_model=RecommendationsOut)
def get_recommendations(
    limit: int = 20,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> RecommendationsOut:
    """
    Personalised recommendations from the user's taste vector.

    Returns a `state` + `movies` object (not a bare list) so the frontend
    can tell "nothing to show because you haven't rated" apart from
    "nothing to show because none of your picks are embedded yet". The
    latter happens often today while the embedding backfill catches up.
    """
    limit = max(1, min(limit, 50))
    vector, watched = taste_vector_for_user(db, user_id=current_user.id)
    if vector is not None:
        neighbours = search_by_vector(
            db,
            query_vector=vector,
            limit=limit,
            exclude_ids=watched,
        )
        return RecommendationsOut(
            state="ok",
            movies=[_movie_to_out(m) for m in neighbours],
        )

    # Empty taste vector: differentiate the three reasons.
    if embedded_movie_count(db) == 0:
        return RecommendationsOut(state="empty_catalogue", movies=[])
    if user_rated_count(db, user_id=current_user.id) == 0:
        return RecommendationsOut(state="cold_start", movies=[])
    # User has rated movies but none of them are embedded (yet).
    return RecommendationsOut(state="awaiting_embeddings", movies=[])


@app.get("/api/search", response_model=SearchOut)
def search_movies(
    q: str,
    limit: int = 20,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> SearchOut:
    """
    Free-text semantic search over the catalogue.

    Auth required (semantic features are a signed-in benefit per ADR-008).
    The query is embedded with Gemini's RETRIEVAL_QUERY task type — see
    ADR-007 on asymmetric retrieval. Each call costs one Gemini request,
    so we cap `limit` at 50 and reject empty queries fast.
    """
    q = q.strip()
    if not q:
        raise HTTPException(status_code=400, detail="Query must not be empty.")
    if len(q) > 500:
        raise HTTPException(status_code=400, detail="Query too long (max 500 chars).")
    limit = max(1, min(limit, 50))

    if embedded_movie_count(db) == 0:
        raise HTTPException(
            status_code=503,
            detail=(
                "Embeddings not populated. Run "
                "`python api.py --backfill-embeddings` first."
            ),
        )

    results = search_by_query_text(db, query=q, limit=limit)
    return SearchOut(query=q, movies=[_movie_to_out(m) for m in results])
