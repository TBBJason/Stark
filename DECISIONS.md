# Architectural Decision Log (ADR)

This log tracks significant architectural, database, algorithm, security, and API design choices. Entries are immutable; if a decision changes, add a new ADR that supersedes the old one, preserving the evolution.

---

## ADR Template

Copy this template for each new decision:

```markdown
## ADR-NNN: <Title>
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
```

---

## ADR-001: Dual-URL Postgres Setup (Pooled + Direct)

- **Date:** 2026-11-30
- **Status:** Accepted
- **Area:** Database | Deployment
- **Concept Tags:** `neon`, `pgbouncer`, `connection-pooling`, `migration-safety`
- **Context & Problem:** Neon serverless Postgres with PgBouncer pooling (`-pooler` mode) is cost-effective and auto-scales, but transaction pooling breaks Alembic DDL (advisory locks, `CREATE INDEX CONCURRENTLY`, etc.). We need low-latency pooled queries for the API and unpooled direct access for schema migrations.
- **Decision:** Use two connection strings: `DATABASE_URL` (pooled, `pool_size=1, max_overflow=2`) for FastAPI queries, `DATABASE_URL_DIRECT` (unpooled) for Alembic migrations. Alembic `env.py` reads `DATABASE_URL_DIRECT`; FastAPI `database.py` reads `DATABASE_URL`.
- **Alternatives Considered & Why Rejected:**
  - *Disable pooling entirely:* Defeats the cost/scale benefit of Neon; unworkable.
  - *Use session pooling mode:* Still breaks DDL; Alembic requires transaction pooling bypass.
  - *Migrate outside transactions:* Risky; Alembic is designed around transactional safety.
- **Trade-offs & Failure Modes:** Developers must remember to set both env vars locally or Alembic fails silently (uses wrong connection). If `DATABASE_URL_DIRECT` is not set in production, schema changes will hang. Vercel env config must include both.

---

## ADR-002: Glicko-2 Rating Algorithm (Future Implementation)

- **Date:** 2026-11-30
- **Status:** Accepted
- **Area:** Algorithm | Backend
- **Concept Tags:** `glicko-2`, `rating-system`, `matchup-aggregation`
- **Context & Problem:** Pairwise movie ranking requires a principled rating system to aggregate user preferences and suggest meaningful matchups. Glicko-2 is proven, accounts for rating volatility, and naturally handles sparse match histories.
- **Decision:** Implement Glicko-2 as the backend rating algorithm. Each user has a rating (µ), rating deviation (φ), and volatility (σ). After each matchup submission, update these parameters via Glicko-2 formulas.
- **Alternatives Considered & Why Rejected:**
  - *Simple Elo:* Ignores volatility and rating uncertainty; weaker for sparse histories.
  - *TrueSkill:* Proprietary, overkill for 1v1 pairwise ranking.
  - *Bayesian preference model:* Theoretically sound but requires MCMC inference; too slow for real-time matchup selection.
- **Trade-offs & Failure Modes:** Glicko-2 formulas are complex; tuning parameters (decay, vol convergence) requires empirical testing (see `analysis/` R scripts). Poor parameter choices lead to rating drift or stale rankings. If not implemented correctly, matchup selection becomes random or biased.

---

## ADR-003: Monolithic Frontend (React Single File, Future Refactor)

- **Date:** 2026-11-30
- **Status:** Accepted (Temporary)
- **Area:** Frontend | Architecture
- **Concept Tags:** `react`, `vite`, `ui-structure`, `refactor-path`
- **Context & Problem:** Prototype was built as a single `src/App.jsx` (~47 KB) for speed. This is maintainable for MVP but will become unwieldy as features grow (user auth, settings, analytics, matchup history, ranking charts).
- **Decision:** Accept monolithic structure for now. Future refactor path: extract components (Matchup, Catalogue, Rankings, Auth) into `src/components/` as complexity exceeds 100 KB.
- **Alternatives Considered & Why Rejected:**
  - *Componentize now:* Premature; uncertain UI patterns.
  - *Next.js / Remix:* Adds server complexity for a client-heavy app; defeats Vite's speed.
- **Trade-offs & Failure Modes:** Maintenance friction on large features. Component extraction refactor will require careful state lifting and testing. Delaying refactor risks UI state bugs and onboarding friction for future contributors.

---

