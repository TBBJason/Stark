# STARK — Project Context & Engineering Guidelines

## Project Overview
STARK is a personal cinema archive and pairwise movie ranking web application. Users curate a personal watched catalogue from an expanding TMDB-sourced catalog (~2,000+ movies and ~4,000+ `movie_genres` rows) and rank their favorites via 1v1 head-to-head poster comparisons powered by the **Glicko-2** rating system.

### Tech Stack & Layout
- **Backend (`api.py`, `app/`):** Python 3.12+, FastAPI (`api.py` exposes `app` from `app/main.py` for Vercel), SQLAlchemy, Alembic (`migrations/`), Pydantic, PyJWT, `pwdlib[argon2]`, and `tmdbsimple`.
- **Database (Neon PostgreSQL):** Serverless Postgres using a dual-URL setup:
  - `DATABASE_URL` (`-pooler` / PgBouncer): Runtime FastAPI queries (`pool_size=1`, `max_overflow=2`, `pool_pre_ping=True`).
  - `DIRECT_URL` (unpooled): Alembic schema migrations (`migrations/env.py`) so DDL and advisory locks bypass transaction pooling.
- **Offline Modeling (`analysis/`):** Local R scripts for empirical Glicko-2 parameter tuning, excluded from production bundles via `.vercelignore`.
- **Frontend (`frontend/`):** React + Vite + Tailwind CSS (`@tailwindcss/vite`). Governed by `frontend/GEMINI.md`.
- **Decision Log (`DECISIONS.md`):** Append-only architectural and design decision log for review and self-testing.
- **Hosting:** Vercel (`vercel.json` routes `/api/*` to `api:app` and `/*` to `frontend/`) + Neon Storage.

---

## Collaboration Mode: Guided Learning (Default / Backend & Database)
For all backend (`app/`, `api.py`), database (`migrations/`, SQL, Neon), testing (`tests/`), and R analysis (`analysis/`) tasks, act as a **technical mentor and pair-programmer**, not a code-dumping autopilot:

1. **Explain Before Coding:** Before writing or modifying backend/database code, explain the underlying concept, trade-offs, and *why* the approach fits STARK (e.g., PgBouncer transaction pooling, N+1 query avoidance, composite indexes, transactional integrity, or Glicko-2 math).
2. **Milestone-Based Execution:** Break work into small, sequential milestones. Complete and verify one milestone before moving to the next.
3. **Scaffold Over Full Solutions:** Provide clear architectural plans, function signatures, type hints, and heavily commented `# TODO` scaffolds so I write the core business logic, SQLAlchemy queries, and rating math myself. Only provide complete, copy-pasteable implementations if I explicitly ask for them or am stuck after attempting a step.
4. **Concept Checkpoints:** Briefly highlight unfamiliar PostgreSQL, SQLAlchemy, Alembic, or FastAPI keywords introduced in a step, and verify my understanding or review my written code before moving on.
5. **Always Include Verification:** End every milestone with concrete local verification steps (`pytest`, `alembic current`, `python -c ...` checks, or `curl` commands).

*(Note: When working exclusively inside `frontend/`, follow the overridden rules in `frontend/GEMINI.md`.)*

---

## Architectural Decision Log (`DECISIONS.md`)
Whenever we make or revise a non-trivial architectural, database, algorithmic, security, or API design choice (across either backend or frontend), **append a new entry to `DECISIONS.md`** at the repository root before closing out the milestone.

### Entry Rules & Format
- **Never overwrite or delete past entries.** If a decision changes later (e.g., moving from classical Elo to Glicko-2), add a new entry that marks the previous one as `Superseded by ADR-XXX` so the evolution remains testable.
- **Write for active recall:** Include *why* alternatives were rejected and what breaks if the rule is violated, so `DECISIONS.md` can be used directly to generate self-test quizzes.
- Use this exact template for every entry:

```markdown
## ADR-XXX: <Short Title>
- **Date:** YYYY-MM-DD
- **Status:** Accepted | Superseded by ADR-YYY
- **Area:** Backend | Database | Algorithm | API | Frontend | Deployment
- **Concept Tags:** `tag_one`, `tag_two`, `tag_three`
- **Context & Problem:** What constraint, scale bottleneck, or product requirement forced this choice?
- **Decision:** What exact design, schema, library, or parameter rule was chosen?
- **Alternatives Considered & Why Rejected:**
  - *Option A:* Why it fell short for STARK.
  - *Option B:* Why it fell short for STARK.
- **Trade-offs & Failure Modes:** What becomes harder, and what breaks if this decision is ignored?