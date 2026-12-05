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


## ADR-004: Guest (Unauthenticated) Ranking Flow

- **Date:** 2026-12-05
- **Status:** Accepted
- **Area:** API | Frontend | Backend
- **Concept Tags:** `guest-flow`, `localstorage`, `conversion`, `random-sampling`
- **Context & Problem:** Signed-out visitors land on `/` and have no way to try the core interaction (pairwise ranking) before committing to an account. We want them to feel the product in <10 seconds without filling a form, and keep their picks if they sign up.
- **Decision:**
  - New endpoint `GET /api/matchup/random` (no auth) returns two distinct random movies with `poster_path IS NOT NULL`, using `ORDER BY random() LIMIT 2` on the `movies` table.
  - All guest state lives in `localStorage` under key `stark:guest:v1` as `{ ratings: {...}, matches: [...] }`. Client runs Glicko-2 (see ADR-005) to mirror signed-in math exactly.
  - On signup, if the user opts in, the request body carries `guest_matches` (append-only match log). The backend replays the log to seed `user_movies` and `glicko_matches` so the signed-in state is indistinguishable from one earned post-signup. Opting out clears localStorage with no server call.
- **Alternatives Considered & Why Rejected:**
  - *Reuse `GET /api/matchup` with no auth:* That endpoint will draw from the user's watched catalogue; semantics differ and overloading it muddies the contract.
  - *Server-side guest sessions (cookie or anon JWT):* Adds a persistence layer and a GDPR surface for a flow that works fine entirely on the client.
  - *Migrate live ratings only (not the match log):* Loses pre/post snapshots, so the audit log and future param-tuning replay break.
- **Trade-offs & Failure Modes:**
  - `ORDER BY random()` is a seq scan + sort. Fine at 7k rows (<10ms); needs `TABLESAMPLE` or random-offset tricks if the catalogue ever exceeds ~1M rows.
  - A guest who clears browser storage loses their picks silently. We surface this on the landing page ("nothing is saved to an account").
  - If a guest ranks before Glicko-2 lands on the backend and then signs up, replaying the match log on the server MUST use identical τ and update formulas or the migrated state will drift from what the user saw as a guest. Backend and client must share a single reference implementation (test fixture: Glickman's 2013 worked example).

---

## ADR-005: Glicko-2 Defaults and Shared Reference Implementation

- **Date:** 2026-12-05
- **Status:** Accepted
- **Area:** Algorithm | Frontend | Backend
- **Concept Tags:** `glicko-2`, `tau`, `shared-impl`, `rating-period`
- **Context & Problem:** Both the guest flow (client) and the signed-in flow (backend, future) must produce identical ratings for the same sequence of matches. We also need an initial choice for τ (the system constant that bounds volatility change per period) before the R analysis pipeline exists to tune it empirically.
- **Decision:**
  - τ = 0.5 as the initial system constant (within Glickman's recommended 0.3–1.2 range). Noted as provisional pending `analysis/` work.
  - Initial state for a new movie: r = 1500, RD = 350, σ = 0.06.
  - Rating period semantics: each pick is treated as its own period (one match per period). This matches how the user experiences the feedback loop — immediate.
  - Conservative leaderboard score = r − 2·RD, matching `user_movies.conservative_score` and the `ix_user_movies_user_conservative_score` index.
  - Canonical reference implementation lives at `frontend/src/glicko2.js`. When the backend implementation is written, it must reproduce Glickman's 2013 worked example (r=1500/RD=200 vs three opponents → r'≈1464.06, RD'≈151.52, σ'≈0.05999) to within 0.01 rating / 0.0001 volatility, same as `frontend/src/glicko2.test.mjs`.
- **Alternatives Considered & Why Rejected:**
  - *Batch rating periods (daily / per-session):* Theoretically more stable, but hides the immediate reward of a pick — the thing the UX relies on.
  - *τ = 0.3 or τ = 1.2:* Chose the midpoint until we have data; endpoints make volatility either sluggish or jumpy without evidence either way.
  - *One-sided updates (only move the winner):* Cheaper but violates Glicko-2; produces biased ratings on sparse match graphs.
- **Trade-offs & Failure Modes:**
  - Per-match rating periods make RD shrink faster than classical Glicko-2 assumes. This matters most for heavily-compared movies; if ratings feel "stuck" after dozens of picks, raise τ or batch periods — don't lower initial RD.
  - Any divergence between the client and backend implementations will make signup migration produce a different leaderboard than the guest saw. Keep the Glickman fixture test in CI once CI exists.
  - Changing τ later invalidates historical `glicko_matches` snapshots for replay purposes. A future ADR supersedes this one if we retune.

---

## ADR-006: Retrieval Stack — pgvector + MCP, Dropping LangGraph/DSPy

- **Date:** 2026-12-05
- **Status:** Accepted
- **Area:** Backend | Algorithm | API | Deployment
- **Concept Tags:** `pgvector`, `embeddings`, `mcp`, `recommendations`, `retrieval`, `single-user`
- **Context & Problem:** The Recommendations tab is a stub, and we want two things: (a) an in-app rec list that loads fast and feels personal, and (b) a conversational entry point ("what should I watch tonight if I'm sad and I want something like *Lost in Translation*") that leans on an LLM's mood reasoning rather than schematizing mood ourselves. The original proposal bundled pgvector, an MCP wrapper, LangGraph orchestration, and DSPy prompt-tuning. For STARK's scale (7,267 movies, single-user personal app) most of that stack is architecture theater; the pieces that actually earn their keep are pgvector and MCP.
- **Decision:**
  1. **pgvector in Neon.** One embedding per movie over `title + overview + genre names`. Stored as `movies.embedding vector(1536)` (OpenAI `text-embedding-3-small`). HNSW index for sub-100ms nearest-neighbour queries. Alembic migration installs the extension and adds the column.
  2. **In-app `/api/recommendations` endpoint.** Builds a "taste vector" by averaging the user's top-N embeddings weighted by Glicko conservative score (`r − 2·RD`), does a pgvector nearest-neighbour search against unwatched movies, returns top 20. No LLM in the hot path.
  3. **MCP server (`stark-mcp`) wrapping the same retrieval functions** as a small set of tools — `get_my_top_movies`, `find_similar`, `search_movies`, `get_recent_picks`. Mood / intent / conversational framing is Claude's job: STARK returns 30–50 candidates; Claude filters and explains.
  4. **Local stdio deployment** for MCP. Registered in `~/Library/Application Support/Claude/claude_desktop_config.json`, points at the same `DATABASE_URL`. Not deployed to Vercel (MCP is stateful; Vercel serverless is not).
  5. **Single-user auth.** MCP tools read a hardcoded `STARK_USER_ID` from the server's env. No token exchange, no scoping. This is load-bearing — see failure modes.
  6. **No LangGraph. No DSPy.** A linear 3-node pipeline is three functions; doesn't need an orchestrator. DSPy on 20–30 queries is few-shot prompting with extra steps; its optimizers want hundreds of labeled examples.
  7. **Order of operations is fixed:** pgvector migration + batch embed → in-app `/api/recommendations` → MCP wrapping the retrieval functions. MCP tools call the same repository layer as REST; no duplicated query logic.
- **Alternatives Considered & Why Rejected:**
  - *LangGraph for Parse-Intent → Retrieve → Rerank:* Linear pipeline, no cycles, no conditional branching. The orchestrator pays off for cyclic tool-use loops or state machines; here it adds a dependency and a mental tax with no functional win.
  - *DSPy prompt tuning:* MIPRO / BootstrapFewShot optimizers want hundreds of labeled examples. With 20–30 queries you're running few-shot prompting while paying for the framework.
  - *In-memory cosine matrix instead of pgvector:* 7k × 1536 fits in RAM, but Vercel serverless functions get cold-started and re-load the matrix every time. pgvector pushes that cost to Neon where it's indexed and cached.
  - *Encode mood as a tag or vector dimension:* Vocabulary bloat, migration churn, and worse than Claude filtering `overview` text per query. Mood changes per user per night; a schema can't.
  - *Build a chat UI inside STARK:* Reinvents Claude Desktop. The whole point of MCP is that Claude is the conversation layer and STARK is the tool.
  - *Local `sentence-transformers` embeddings instead of OpenAI:* 90MB model weights pushes the Vercel bundle past the 250MB serverless limit. OpenAI API at ~$0.10 for the full one-time embed is the right trade.
  - *Encode user ratings into a per-user LoRA / fine-tuned reranker:* Overbuilt at this scale. The taste vector (weighted average of embeddings by Glicko score) captures the same signal without a training step. Revisit if the catalogue grows past ~50k rows.
- **Trade-offs & Failure Modes:**
  - **Single-user assumption is load-bearing.** The day a second user exists, every MCP tool is effectively a privilege escalation — any Claude session on this machine can read any user's leaderboard. Multi-user requires per-user tokens, tool scoping, and a rethink of how the MCP server is launched. A future ADR must supersede this one before `users` has more than one row.
  - **MCP tools and REST endpoints must share a single repository layer.** If they drift (one adds a filter, the other doesn't) Claude will recommend different movies than the Recommendations tab shows for the same user — a confidence-breaking inconsistency that's hard to debug. Keep retrieval logic in `app/repositories/`, not in route handlers or MCP tool functions.
  - **Embedding staleness.** New movies from `python api.py` won't have embeddings until a backfill runs. Add `--backfill-embeddings` as a sibling to `--backfill-posters` and wire it into the ingest flow.
  - **pgvector cold-start cost on Neon.** First query after idle suspend wakes the DB *and* loads the HNSW index pages; expect ~500ms on the first call. Acceptable for a tab click; worth caching Claude Desktop's first retrieval of the session.
  - **"Watch tonight" latency floor.** Claude chains ~2 tool calls per answer. Each call is ~100ms retrieval + ~300ms round-trip. ~800ms is the floor before Claude even starts generating. Keep tool responses small (don't return `overview` text until the tool that needs it) or the context-window and transfer costs compound.
  - **Embedding model lock-in.** Switching from `text-embedding-3-small` later requires re-embedding the entire catalogue and rebuilding the HNSW index. Cheap at 7k rows (~$0.10, minutes); don't let it grow to 500k before deciding the model is wrong.

---

## ADR-007: Gemini Embeddings (Supersedes OpenAI Choice in ADR-006)

- **Date:** 2026-12-05
- **Status:** Accepted — supersedes the embedding-model portion of ADR-006
- **Area:** Backend | Algorithm
- **Concept Tags:** `gemini`, `embeddings`, `matryoshka`, `asymmetric-retrieval`, `vendor-lock`
- **Context & Problem:** ADR-006 picked OpenAI `text-embedding-3-small` at 1536-dim. The project already has Gemini Pro access and no OpenAI budget, so switching costs zero and keeps the free tier in play for low-volume personal use. The schema (`vector(1536)` + HNSW index) is the expensive bit to change; the model choice is cheap to swap *as long as we do it before the one-time backfill*.
- **Decision:**
  - Use `gemini-embedding-001` via `google-genai` for both catalogue embeddings and runtime query embeddings.
  - Keep `EMBEDDING_DIM = 1536`. Gemini's Matryoshka Representation Learning (MRL) returns a valid truncated vector at any requested size ≤ 3072, so no migration is needed.
  - Use **asymmetric task types**: `RETRIEVAL_DOCUMENT` for the catalogue backfill (one vector per movie, stored), `RETRIEVAL_QUERY` for user queries and seed-movie lookups at request time. Google's retrieval models are trained with this split; matching both sides improves nearest-neighbour quality.
  - Keep `app/embeddings.py` as the single boundary. Rest of the pipeline (`app/repositories/retrieval.py`, `/api/recommendations`, `/api/movies/{id}/similar`, future MCP tools) is model-agnostic.
- **Alternatives Considered & Why Rejected:**
  - *Stay on OpenAI `text-embedding-3-small`:* Needs a billing relationship the project doesn't have. Equivalent quality for this use case.
  - *Switch dim to 768 for cheaper storage/index:* MRL lets us keep 1536 "for free". Dropping to 768 would require re-migrating `movies.embedding` and rebuilding the HNSW index for marginal savings at 7k rows. Revisit if the catalogue ever passes ~500k.
  - *Use the same task type on both sides:* Simpler mental model, measurably worse recall. Gemini's eval shows ~2–4 point MRR gain from asymmetric typing on retrieval benchmarks.
  - *Local `sentence-transformers`:* Same 90MB Vercel-bundle problem ADR-006 called out. Still disqualifying.
- **Trade-offs & Failure Modes:**
  - **Model lock-in is now load-bearing.** Vectors from different embedding models — even at the same dimensionality — are NOT comparable under cosine distance. If we ever switch models (quality concern, Google price change, outage), we must re-embed the entire catalogue AND rebuild the HNSW index before the first query, or ranking silently breaks. Add an `embedding_model` or `embedding_version` column before any such switch.
  - **Free-tier rate limits** (~100 req/min, ~1000 req/day) make the one-time backfill a single-day job at batch size 100 (~73 requests). Plenty of headroom. Runtime query embeddings are the ongoing cost; one call per `/api/recommendations` hit and one per MCP `search_movies` call. Still fits free tier for personal use; paid tier removes the cap for pennies/month if usage grows.
  - **Document-side vs query-side vector asymmetry is a correctness trap.** Embedding a seed MOVIE with `RETRIEVAL_QUERY` would silently degrade neighbours. The helper split in `app/embeddings.py` makes this hard to get wrong: `embed_texts` is document-side, `embed_query` is query-side, nothing else is exposed.
  - **No cross-vendor fallback.** If Gemini's API is down, both the Recommendations tab and the MCP tools lose their query path. Acceptable at personal-use scale; a future ADR should add a cache or a cross-vendor fallback if STARK ever has users.
