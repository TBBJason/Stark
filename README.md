# STARK

Personal cinema archive and pairwise movie ranking web app. Browse a TMDB-sourced catalog, log watched films, and build a personal ranking ladder through 1v1 head-to-head poster comparisons powered by Glicko-2.

**Live:** [stark-red-ten-72.vercel.app](https://stark-red-ten-72.vercel.app/)

## How It Works

1. **Archive:** Search and filter a catalog of 2,000+ movies by title, genre, or watch status to curate your personal watched list.
2. **Compare:** Pick favorites in 5-match 1v1 sprints. Each comparison updates both films' Glicko-2 parameters (`rating`, `rating_deviation`, `volatility`) and records an immutable match snapshot so choices can be undone cleanly.
3. **Rankings:** View your personal leaderboard ordered by conservative score ($r - 2 \cdot RD$), keeping newly added films from jumping to #1 before enough comparisons narrow their uncertainty.

## Stack

- **Backend:** Python 3.12+, FastAPI (`api.py` -> `app/main.py`), SQLAlchemy, Alembic
- **Database:** Neon PostgreSQL (PgBouncer `-pooler` for runtime queries, direct unpooled connection for Alembic migrations)
- **Frontend:** React, Vite, Tailwind CSS (`frontend/`)
- **Offline Modeling:** R scripts in `analysis/` for empirical Glicko-2 parameter tuning (excluded from production builds)
- **Hosting:** Vercel (`vercel.json` routes `/api/*` to FastAPI and `/*` to the Vite bundle)

## Project Structure

```text
├── api.py              # Vercel FastAPI entrypoint & TMDB CLI importer
├── app/                # FastAPI routes, SQLAlchemy models, repositories, Glicko-2 engine
├── frontend/           # React + Vite + Tailwind UI
├── migrations/         # Alembic schema revisions
├── analysis/           # Offline R parameter-tuning scripts
├── tests/              # Pytest suite
├── DECISIONS.md        # Architectural decision log
└── vercel.json         # Production routing config