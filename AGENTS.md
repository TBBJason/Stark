# STARK — Agent Context Guide

## Project Overview

**STARK** is a personal cinema archive and pairwise movie ranking web application. Users curate a watched catalogue from a TMDB-sourced database (~2,000+ movies) and rank favorites via 1v1 head-to-head poster comparisons powered by the **Glicko-2** rating system.

**Current Status:** Backend API endpoints are unimplemented; frontend exists and routes all calls to `/api/*` paths that don't yet exist. Rating algorithm (Glicko-2) is a future task.

---

## Tech Stack & Layout

### Backend (Python 3.12+)
- **Framework:** FastAPI (entrypoint `api:app` for Vercel, but `app/main.py` is empty—needs wiring)
- **ORM:** SQLAlchemy 2.x
- **Migrations:** Alembic (`migrations/` auto-generate from `app/models.py`)
- **Database:** Postgres (Neon serverless, dual-URL setup: pooled `DATABASE_URL` for queries, unpooled `DATABASE_URL_DIRECT` for DDL)
- **Auth:** PyJWT + pwdlib[argon2]
- **Data ingest:** tmdbsimple (TMDB API client)
- **Testing:** stdlib `unittest` (not pytest) in `tests/test_normalize_data.py`

**Key files:**
- `api.py` — TMDB ingest script (run once to seed movies/genres)
- `app/models.py` — SQLAlchemy models: User, Movie, Genre, MovieGenre, Rating
- `app/repositories/movies.py`, `app/repositories/genres.py` — ORM upsert logic
- `normalize_data.py` — Pure data normalization functions
- `app/main.py` — **Empty; needs FastAPI routes here**

### Frontend (React 19 + Vite 8)
- **Build:** Vite + Tailwind CSS 4 (`@tailwindcss/vite`)
- **Linting:** ESLint (flat config, `eslint-plugin-react-hooks`, `eslint-plugin-react-refresh`)
- **Scripts:** `npm run dev` (Vite + proxy), `build`, `lint`, `preview`
- **Testing:** None configured
- **API:** All calls use relative paths `/api/*` (no env vars, no base URL config)

**Dev gotcha:** Backend must run on `127.0.0.1:8000` or Vite proxy (`vite.config.js:8-13`) fails.

**UI state:** Monolithic `src/App.jsx` (~47 KB), not componentized.

### Database (Neon Postgres)
- **Migrations:** `alembic upgrade head` to run
- **Pooling:** PgBouncer pooled (`pool_size=1, max_overflow=2, pool_pre_ping=True`)
- **Seed data:** `python api.py` upserts ~2,000 movies and normalizes genres
- **Schema:** User, Movie, Genre, MovieGenre, Rating; unique constraints on `(user_id, movie_id)` ratings and `tmdb_id` movies

### Deployment (Vercel)
- **Routes:** `/api/*` → Python backend (`api:app`), `/*` → React frontend
- **Status:** Backend entrypoint missing; deploy will fail until `app/main.py` is wired
- **Config:** `vercel.json` routes + rewrites already set up

### Offline Analysis (R, TBD)
- **Planned:** `analysis/` directory for empirical Glicko-2 parameter tuning (R scripts)
- **Status:** Not yet built; mentioned in `.vercelignore` as excluded from production

---

## Environment Variables

**Backend (read by `app/database.py` and `migrations/env.py`):**
- `DATABASE_URL` — Pooled Postgres connection (runtime queries)
- `DATABASE_URL_DIRECT` — Unpooled Postgres connection (Alembic DDL)
- `TMDB_API_KEY` — TMDB API key for `api.py` ingest

Frontend has no env vars; all API endpoints are relative paths.

---

## Running Locally

### Backend (FastAPI, once wired)
```bash
# Install deps
pip install -r requirements.txt

# Set env vars
export DATABASE_URL="postgresql://user:pass@localhost/stark"
export DATABASE_URL_DIRECT="postgresql://user:pass@localhost/stark?sslmode=disable"
export TMDB_API_KEY="your_key"

# Run migrations
alembic upgrade head

# Run dev server (once app/main.py has FastAPI routes)
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

### Seed/Ingest (one-time)
```bash
python api.py  # Upserts ~2000 movies from TMDB (1990–2015)
```

### Frontend
```bash
cd frontend
npm install
npm run dev  # Vite dev server + proxy to http://127.0.0.1:8000
```

Then visit `http://localhost:5173`.

### Tests
```bash
# Backend (unittest)
python -m unittest tests/test_normalize_data.py

# Frontend
# (No test framework configured yet)
```

---

## Critical Gotchas & WIP

- **Backend not wired:** `app/main.py` is empty. No endpoints exist yet. Routes to design/implement:
  - `GET /api/genres` — list all genres
  - `GET /api/movies` — list movies (paginated?)
  - `GET /api/matchup` — fetch two random movies for ranking
  - `GET /api/catalogue` — list user's watched movies
  - `POST /api/auth/login`, `/api/auth/register` — user auth
  - `POST /api/ratings` — submit a matchup result (updates Glicko-2 rating)

- **Glicko-2 not implemented:** Only schema exists. Rating algorithm and update logic need to be built.

- **Database dual-URL:** Vercel/Neon requires separate pooled and unpooled connections. Must use `DATABASE_URL_DIRECT` for migrations or DDL hangs.

- **Vite proxy:** Dev frontend assumes backend on `127.0.0.1:8000`. If backend is elsewhere, Vite proxy fails.

- **No test framework on frontend:** No Jest/Vitest. UI testing will be manual or requires setup.

- **Monolithic frontend:** `App.jsx` is 47 KB. Future refactor into components recommended if complexity grows.

- **Migration naming:** Two migrations share names (`create_users_table`, `create_movie_tdbm_unique_id`—note typo "tdbm"). Chain is linear; don't delete duplicates without auditing.

---

## How I Work

1. **I ask clarifying questions** when requirements are ambiguous or incomplete
2. **I propose approaches** when there are trade-offs; you decide the direction
3. **I write code directly** for straightforward tasks; scaffolding for complex ones
4. **I verify by default** — run tests, check the app works, etc.
5. **I keep things focused** — do what was asked, avoid premature abstraction

---

## Architectural Decision Log

Significant decisions (architecture, database design, algorithm choices) go in `DECISIONS.md` using the ADR format (see template below). Never overwrite past entries; supersede them with new ADRs if requirements change.

**To create an ADR:**
```markdown
## ADR-XXX: <Short Title>
- **Date:** YYYY-MM-DD
- **Status:** Accepted | Superseded by ADR-YYY
- **Area:** Backend | Database | Algorithm | API | Frontend | Deployment
- **Concept Tags:** `tag_one`, `tag_two`
- **Context & Problem:** What constraint forced this choice?
- **Decision:** What was chosen?
- **Alternatives Considered & Why Rejected:**
  - *Option A:* Why rejected.
  - *Option B:* Why rejected.
- **Trade-offs & Failure Modes:** What breaks if ignored?
```
