# STARK — Agent Context Guide

## Project Overview

**STARK** is a personal cinema archive and pairwise movie ranking web application. Users curate a watched catalogue from a TMDB-sourced database and rank favorites via 1v1 head-to-head poster comparisons powered by the **Glicko-2** rating system. Semantic search over movie descriptions is handled by pgvector embeddings.

This document describes the project's architecture and conventions. For moment-in-time status (what's in flight, what's blocked), read recent git history and the working tree, not this file.

---

## Tech Stack & Layout

### Backend (Python 3.12+)
- **Framework:** FastAPI. Routes live in `app/main.py`; `api.py` at the repo root is a one-shot TMDB ingest script, not the HTTP app.
- **ORM:** SQLAlchemy 2.x
- **Migrations:** Alembic (`migrations/` auto-generated from `app/models.py`)
- **Database:** Postgres (Neon serverless) with the **pgvector** extension for semantic search. Dual-URL setup: pooled `DATABASE_URL` for runtime queries, unpooled `DATABASE_URL_DIRECT` for Alembic DDL.
- **Auth:** PyJWT + pwdlib[argon2]
- **Data ingest:** tmdbsimple (TMDB API client)
- **Embeddings:** google-genai (`gemini-embedding-001`, Matryoshka-truncated to 1536 dims)
- **Testing:** stdlib `unittest` (not pytest), under `tests/`

**Key files:**
- `app/main.py` — FastAPI app, routes, Pydantic response models
- `app/models.py` — SQLAlchemy models (User, Movie, Genre, MovieGenre, Rating, plus the pgvector column on Movie)
- `app/schemas.py` — shared Pydantic schemas
- `app/database.py` — engine + `SessionLocal`, reads `DATABASE_URL` / `DATABASE_URL_DIRECT`
- `app/embeddings.py` — Gemini embedding client, rate-limiting, retry policy
- `app/repositories/` — ORM query layer; one module per domain (`movies`, `genres`, `matchups`, `retrieval`)
- `app/importers/` — TMDB ingest helpers used by `api.py`
- `api.py` — standalone script to upsert movies/genres from TMDB
- `normalize_data.py` — pure data normalization helpers

### Frontend (React 19 + Vite 8)
- **Build:** Vite + Tailwind CSS 4 (`@tailwindcss/vite`)
- **Linting:** ESLint (flat config, `eslint-plugin-react-hooks`, `eslint-plugin-react-refresh`)
- **Scripts:** `npm run dev` (Vite + proxy), `build`, `lint`, `preview`
- **Testing:** none configured
- **API:** all calls use relative paths `/api/*` (no env vars, no base URL config)
- **UI state:** the app is centred on `src/App.jsx`. It's intentionally not aggressively componentized; if it becomes unwieldy, extract rather than rewrite.

**Dev gotcha:** backend must run on `127.0.0.1:8000` or the Vite proxy (`vite.config.js`) won't reach it.

### Database (Neon Postgres)
- **Migrations:** `alembic upgrade head`
- **Pooling:** PgBouncer-friendly settings (`pool_size=1, max_overflow=2, pool_pre_ping=True`)
- **Extensions:** `vector` (pgvector) is enabled via migration
- **Seed data:** `python api.py` upserts movies and normalizes genres from TMDB
- **Schema:** User, Movie, Genre, MovieGenre, Rating. Unique constraints on `(user_id, movie_id)` ratings and `tmdb_id` movies. Movies carry a `vector` column for semantic search.

### Deployment (Vercel)
- **Routes:** `/api/*` → Python backend (FastAPI), `/*` → React frontend
- **Config:** `vercel.json` routes + rewrites

### Offline Analysis (R, planned)
- **Planned:** `analysis/` directory for empirical Glicko-2 parameter tuning (R scripts), excluded from production via `.vercelignore`.

---

## Environment Variables

**Backend (read by `app/database.py`, `app/embeddings.py`, and `migrations/env.py`):**
- `DATABASE_URL` — pooled Postgres connection (runtime queries)
- `DATABASE_URL_DIRECT` — unpooled Postgres connection (Alembic DDL)
- `TMDB_API_KEY` — TMDB API key for `api.py` ingest
- `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) — required for the embeddings backfill and any route that embeds queries

Frontend has no env vars; all API endpoints are relative paths.

---

## Running Locally

### Backend (FastAPI)
```bash
pip install -r requirements.txt
```

```bash
export DATABASE_URL="postgresql://user:pass@localhost/stark"
```

```bash
export DATABASE_URL_DIRECT="postgresql://user:pass@localhost/stark?sslmode=disable"
```

```bash
export TMDB_API_KEY="your_key"
```

```bash
export GEMINI_API_KEY="your_key"
```

```bash
alembic upgrade head
```

```bash
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

### Seed / ingest (one-time)
```bash
python api.py
```

### Frontend
```bash
cd frontend && npm install && npm run dev
```

Then visit `http://localhost:5173`.

### Tests
```bash
python -m unittest discover tests
```

Frontend has no test framework configured yet.

---

## Operational Gotchas

- **Database dual-URL:** Neon requires a pooled URL for runtime and an unpooled URL for DDL. Use `DATABASE_URL_DIRECT` for Alembic or migrations hang.
- **Vite proxy:** the dev frontend assumes the backend is at `127.0.0.1:8000`. If it's elsewhere, the proxy will silently 404.
- **Embedding rate limits:** `app/embeddings.py` enforces a minimum delay between Gemini requests and caps retry waits so a daily-quota 429 fails fast instead of hanging the backfill.
- **Migration file names:** several migrations in the chain share near-identical names (including a historical typo, `tdbm` for `tmdb`). The chain is linear via `down_revision`; don't delete or rename files to "clean up" without auditing the revision graph.
- **`api.py` vs `app/main.py`:** `api.py` at the repo root is a CLI ingest script. The HTTP app entry point is `app.main:app`. Don't conflate them.
- **No frontend test framework:** UI changes are verified manually or by running the app. If you need tests, add Vitest rather than inventing a bespoke setup.

---

## How I Work

1. **I ask clarifying questions** when requirements are ambiguous or incomplete.
2. **I propose approaches** when there are trade-offs; you decide the direction.
3. **I write code directly** for straightforward tasks; scaffolding for complex ones.
4. **I verify by default** — run tests, check the app works, etc.
5. **I keep things focused** — do what was asked, avoid premature abstraction.

---

## Architectural Decision Log

Significant decisions (architecture, database design, algorithm choices) go in `DECISIONS.md` using the ADR format below. Never overwrite past entries; supersede them with new ADRs if requirements change.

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
