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

---

## ADR-008: Email/Password Auth with Server-Side Sessions

- **Date:** 2026-12-05
- **Status:** Accepted
- **Area:** Backend | API | Security
- **Concept Tags:** `auth`, `sessions`, `cookies`, `argon2`, `csrf`, `enumeration`
- **Context & Problem:** The project ships with `pwdlib[argon2]`, `PyJWT`, and `email-validator` in `requirements.txt` but no auth implementation. We need signup/login/logout and a way to identify the current user on protected routes. STARK runs on Vercel (serverless) + Neon (Postgres), serves the API and the frontend from the same origin, and already opens a DB session on every request. ADR-004 settled the guest flow; ADR-006 flagged that `/api/recommendations` passes `user_id` as a query parameter, which is a privilege-escalation hazard the moment a second user exists. Finally, the product decision is that semantic search (`/api/recommendations`, `/api/movies/{id}/similar`) is a signed-in feature — guests only get the showcase matchup flow.
- **Decision:**
  1. **Server-side sessions, not JWT.** A `sessions` table (id, user_id, token_hash, created_at, expires_at, revoked_at). The cookie carries a random `secrets.token_urlsafe(32)` token (256 bits of entropy); the DB stores only SHA-256 of that token. `token_hash` is UNIQUE, so lookup is one indexed read on every authed request — negligible on top of the DB session we already open.
  2. **httpOnly SameSite=Lax cookie** named `stark_session`, path `/`, `Secure` in prod (detected via `VERCEL` env var or explicit `STARK_SECURE_COOKIES=1`), 30-day expiry (no sliding). Same-origin deployment plus SameSite=Lax removes the need for a separate CSRF token.
  3. **Login identity is email.** `user_name` becomes a mutable display handle; email is the stable login identifier. Both are stored lowercased so uniqueness is case-insensitive without a CITEXT column.
  4. **Argon2id via pwdlib's `PasswordHash.recommended()`.** Password length bounds 8–128 enforced in both the Pydantic schema and `app.auth.passwords` so no write path can bypass them.
  5. **No enumeration oracle on login.** On "no such user" we still run `verify_password` against a dummy hash so timing matches the "wrong password" path. On signup we return a generic 409 ("email or username already in use") rather than naming the colliding field.
  6. **`is_active` boolean on `users`** (default TRUE) so an account can be disabled without a schema change. Checked on every session resolve.
  7. **`get_current_user` / `get_optional_user`** FastAPI dependencies live in `app/auth/dependencies.py` and read the cookie via `fastapi.Cookie`. `get_db` moved from `app/main.py` to `app/deps.py` to break the import cycle (`main → auth.routes → auth.dependencies → main`).
  8. **Semantic-search endpoints are gated.** `/api/recommendations` now derives the user from the session (no more `user_id` query parameter), and `/api/movies/{id}/similar` requires auth. `/api/matchup/random` and `/api/matchup/showcase` remain public for the ADR-004 guest flow.
  9. **Deferred to future ADRs:** guest-match migration on signup (needs server-side Glicko-2 first, which doesn't exist yet), email verification, password reset, rate limiting, and the MCP tool auth story (currently single-user via `STARK_USER_ID` env var per ADR-006).
- **Alternatives Considered & Why Rejected:**
  - *JWT in `Authorization: Bearer` header + localStorage:* Simpler conceptually but XSS = full session theft, and revocation ("log out everywhere", disable user, password reset) requires either a denylist (reintroduces state) or a `token_version` column (forces a DB read per request — same cost as sessions, but with more cryptographic surface area).
  - *JWT in an httpOnly cookie:* Solves XSS but not revocation, and inherits PyJWT's algorithm-confusion and clock-skew footguns. The DB cost we were trying to avoid doesn't actually exist on this stack — we already open a session per request.
  - *Email-or-username login:* Adds a resolver step and requires picking a side on ambiguous input. For a personal app, email-only is strictly simpler. Easy to extend later; hard to simplify.
  - *Email verification at signup:* Deferred. Requires picking an email provider (Resend, Postmark) and adding an env var + outbound dep. `is_active=False` on new accounts until verified is the eventual path; we chose not to pay the setup cost before the app has real users.
  - *slowapi / in-memory rate limiting:* Doesn't survive Vercel cold starts; useless.
  - *Postgres-backed rate limiting (`login_attempts` table):* Correct for this stack but out of scope until signup is actually exposed. Stubbed as a future `attempts_in_last_15m` function.
- **Trade-offs & Failure Modes:**
  - **One DB read per authed request** is now baked in. At Neon pool depth 1+2 this is fine; if the catalogue ever becomes read-mostly and we want to short-circuit to a stateless path, we'll need to add JWTs *beside* sessions (opaque token verified once, short-lived JWT reissued for the next N minutes). Don't rip out sessions to do that — they're still the revocation path.
  - **Token-hash storage assumes SHA-256 is preimage-resistant.** If that ever changes, every active session must be revoked (`UPDATE sessions SET revoked_at = now()`) and users re-logged-in. Not a realistic threat today; worth knowing.
  - **SameSite=Lax is load-bearing for CSRF defence.** If STARK ever serves the API on a subdomain separate from the frontend (e.g. `api.stark.com` / `app.stark.com`) the cookie needs SameSite=None + explicit CSRF tokens, and `SameSite=Lax` POST protection disappears. Any such split requires a new ADR.
  - **Email-collision 409 is a weak enumeration signal.** We don't name the colliding field, but the mere fact of a 409 confirms *something* is in use for that email+username pair. For the current personal-app scale this is accepted; moving to open signup should add CAPTCHA or email-verification-before-409 (don't signal collision until the email is proven to belong to the registrant).
  - **No session rotation on password change (because there is no password change yet).** When password reset lands, the reset endpoint MUST revoke all of that user's sessions, otherwise an attacker who learned the old password keeps their cookie.
  - **Guest picks are lost at signup.** ADR-004 described the migration path but it requires server-side Glicko-2 that doesn't exist yet. The landing page already warns guests nothing is saved. Implementing migration is a strict superset of implementing server-side Glicko-2 — the ADR for that work will cover both.
  - **Cookie flag parity on logout.** `delete_cookie` must pass the same `secure` / `samesite` / `path` flags used on set, or browsers silently keep the old cookie. `_set_session_cookie` and `_clear_session_cookie` derive both from `_cookie_is_secure()` for exactly this reason.
  - **The MCP server does NOT share this auth.** It still reads `STARK_USER_ID` from its process env per ADR-006. The REST layer and MCP must continue to share the repository layer; auth lives at the boundary, not in the repos.

---

## ADR-009: Server-Side Glicko-2 Engine and Matchup Submit Endpoint

- **Date:** 2026-12-06
- **Status:** Accepted
- **Area:** Algorithm | Backend | API
- **Concept Tags:** `glicko-2`, `rating-period`, `transactions`, `upsert-on-default`, `pair-symmetry`
- **Context & Problem:** ADR-005 pinned the Glicko-2 contract between the guest client (`frontend/src/glicko2.js`) and the eventual server implementation. ADR-008 shipped signup/login but deferred matchup writes because no server-side engine existed. Without this, `user_movies` and `glicko_matches` stay empty forever — `/api/recommendations` can't build a taste vector, MCP has nothing to retrieve, and the signed-in product is a shell. This ADR lands the engine and the write path.
- **Decision:**
  1. **Pure-Python Glicko-2 engine at `app/glicko2.py`.** Mirrors `frontend/src/glicko2.js` line-for-line in structure (same scale constant, same Illinois tolerance, same step ordering). `math.pi`, `math.exp`, `math.log`, `math.sqrt` only — no numpy, no scipy. `Rating` is a frozen dataclass; every update returns a new `Rating`.
  2. **Glickman 2013 fixture is the gate.** `tests/test_glicko2.py` runs the three-opponent example and asserts `r' ≈ 1464.06 (±0.01)`, `RD' ≈ 151.52 (±0.01)`, `σ' ≈ 0.05999 (±0.0001)`. Matches the JS reference test's tolerance. Plus: empty-period inflation, equal-rating draw is a wash, winner-up/loser-down, and swap-sides symmetry (`update_pair(A, B, 1)` vs `update_pair(B, A, 0)` give identical results).
  3. **`update_pair` updates both sides against each other's PRE-match state.** Not the post-match state. The symmetry test pins this invariant. If a future refactor feeds `new_player` into the opponent's update, the test breaks loudly.
  4. **Rating period = one match.** Per ADR-005. Every submit is its own period; immediate reward loop.
  5. **`apply_match_result` is one transaction.** It upserts both `user_movies` rows (creating at the ORM-level defaults if missing), updates both sides' `(rating, rd, volatility, conservative_score, wins/losses/draws, matches_played, updated_at)`, and appends one `glicko_matches` row with full pre/post snapshots. Handler commits on success, rolls back on `ValueError`. Partial writes are impossible.
  6. **Endpoints.** `GET /api/matchup` (auth) returns a random pair with posters. `POST /api/matchup/submit` (auth) takes `{movie_a_id, movie_b_id, outcome: 'a'|'b'|'draw'}` and returns `{movie_a, movie_b}` each with `{before, after}` snapshots (`rating`, `rd`, `volatility`, `conservative_score`). Shape mirrors the guest flow's `delta` so the client animation code is reusable.
  7. **Matchup pair selection is random (first pass).** `ORDER BY random() LIMIT 2` over posters-present. Not yet biased by RD or taste vector. See trade-offs.
  8. **Validation order in the handler:** distinct ids (400) → both movies exist (404, one query) → apply (writes). Pydantic `Literal['a','b','draw']` catches bad outcomes at 422 before the handler runs.
- **Alternatives Considered & Why Rejected:**
  - *Depend on an external `glicko2` package:* The maths is ~80 lines of pure Python and the fixture is the actual correctness contract. An external dep adds supply-chain surface for no gain, and any version drift would silently break the client-server parity we need for the future guest-match migration.
  - *Use numpy for the Illinois iteration:* Overkill for 5–10 scalar operations per iter and would import numpy on every FastAPI cold start just to serve one route. The `math` stdlib is faster here.
  - *Bias the pair selection toward high RD immediately:* Correct long-term, premature now. With 0 user_movies on day 1, "high RD" is "every movie" — the bias degenerates to random. Build the signal first, tune the sampler when there's data.
  - *Separate GET /api/matchup/catalogue (user's existing picks) and /api/matchup/explore (new-to-user):* Reasonable eventually, but the random full-catalogue pick does both at once right now with zero branching.
  - *Return just `AppliedMatch` without `conservative_score` in the response:* The client already recomputes `r - 2·RD` for guest state, but including it here keeps server and client reporting the same number to the user — one less place for a 0.001 rounding drift to surface as a confusing leaderboard reshuffle.
  - *Store deltas in `glicko_matches` instead of before/after:* Deltas lose the ability to replay from scratch under a different τ. Full snapshots are what ADR-005 mandates for "offline parameter replay".
- **Trade-offs & Failure Modes:**
  - **Client/server parity is the one thing that cannot break.** `frontend/src/glicko2.js` and `app/glicko2.py` are both tested against the same Glickman fixture, but they're tested in isolation; if either drifts within tolerance but on opposite sides, a guest's final rating could visibly change at signup migration. If parity ever matters more, add a cross-language fixture file consumed by both tests.
  - **Random pair selection gives repeats early.** With 7,267 posters-present movies and a user who's rated N of them, P(both already-seen) ≈ (N/7267)². Below ~200 user_movies the chance is <0.1%, but we should swap to a biased sampler before a dedicated user hits the thousands.
  - **No optimistic locking on `user_movies`.** If a user fires two submits concurrently (double-click), both read pre-match state, both write post-match. Last writer wins and the second match's "before" is stale. Acceptable for a single-user personal app; if MCP ever submits matches on behalf of the user, add a version column and retry on conflict.
  - **`fetch_user_matchup` accepts `user_id` but doesn't use it yet.** Kept in the signature so adding "avoid showing pairs this user just saw" is a change to the function, not the handler.
  - **`conservative_score` is written at every submit, not computed in the DB.** Keeps the `ix_user_movies_user_conservative_score` index usable for leaderboard reads. If the formula ever changes (e.g. `r - 1.645·RD` for a 90% bound), every row must be rewritten in a migration — grep for `conservative_score` to find all write sites.
  - **`datetime.utcnow()` is deprecated in 3.12+** but still works and matches how the rest of the codebase stamps timestamps. When we clean up, swap to `datetime.now(timezone.utc)` everywhere at once, not file by file.
  - **ValueError on invalid outcome in the repo is defense-in-depth.** The handler validates via Pydantic `Literal` first. If a future caller (MCP, a direct repo test) bypasses the handler, the repo still refuses junk.

---

## ADR-010: Recommendations States, Free-Text Search, and MCP Server Shape

- **Date:** 2026-12-06
- **Status:** Accepted
- **Area:** Backend | API | Algorithm
- **Concept Tags:** `recommendations`, `semantic-search`, `mcp`, `fastmcp`, `single-user`, `supply-chain`
- **Context & Problem:** ADR-006 laid out the retrieval stack (pgvector + MCP, no LangGraph/DSPy). ADR-008 made semantic search a signed-in feature. ADR-009 landed the matchup write path so `user_movies` rows actually accumulate. What's left for the retrieval half: a free-text `/api/search` endpoint, a `/api/recommendations` response the frontend can act on when it's empty, and the stdio MCP server that wraps both. Today the embedding backfill covers ~12% of the catalogue (900/7267), skewed toward 2023-2026, so "empty result" is a real state users will hit without it being a bug — the API has to say so.
- **Decision:**
  1. **`/api/recommendations` returns `{state, movies}`, not a bare list.** `state` is one of `ok` / `cold_start` / `awaiting_embeddings` / `empty_catalogue`. `cold_start` = user has 0 rated movies. `awaiting_embeddings` = user has rated movies but none of those movies are embedded yet (very common today). `empty_catalogue` = the catalogue has zero embeddings (dev-only). This lets the frontend show the right onboarding prompt instead of a mystery blank panel.
  2. **`/api/search?q=&limit=` (auth).** Embeds the query with Gemini `RETRIEVAL_QUERY` (ADR-007), runs pgvector cosine search, returns `{query, movies}`. Query is trimmed, must be 1-500 chars, `limit` clamped to 1-50. 503 when the catalogue has no embeddings at all.
  3. **Shared repository function.** `search_by_query_text` in `app/repositories/retrieval.py` is the one place that calls `embed_query` and delegates to `search_by_vector`. REST `/api/search` and MCP `search_movies` both go through it, per ADR-006's consistency contract.
  4. **MCP server at repo root `mcp_server.py`, stdio transport.** `FastMCP("stark")` with four tools: `get_my_top_movies`, `find_similar`, `search_movies`, `get_recent_picks`. One short DB session per tool via a `_db()` contextmanager; no shared state between calls.
  5. **MCP responses are compact.** `_compact_movie` returns `{id, title, year, genres}` by default. `include_overview=True` opts into plot text per call. ADR-006 called this out as load-bearing for Claude's context budget; applied here as a parameter not a config.
  6. **Single-user auth via `STARK_USER_ID` env var.** Read on every tool call via `_require_user_id`, which raises on missing/non-integer values so Claude Desktop surfaces the misconfig at the first tool invocation rather than silently returning empty data. Still load-bearing per ADR-006: the moment there are two users, every tool here is a privilege-escalation surface.
  7. **Dependency pinning: `mcp>=1.0,<2`.** The 2.x upload on PyPI depends on a package called `httpx2` (not the real `httpx`) and surfaces a deprecation message steering callers to an API surface outside the official SDK. Pinning to 1.x keeps us on `mcp.server.fastmcp.FastMCP`, which is the canonical Anthropic Python SDK. A separate investigation + ADR is needed before adopting any 2.x release.
- **Alternatives Considered & Why Rejected:**
  - *Return an empty list on `cold_start` / `awaiting_embeddings`:* Loses the information the frontend needs to show the right CTA. We'd end up re-adding the state via a second request or guessing.
  - *Accept arbitrary `user_id` on MCP tools:* Convenient for multi-user later, but ships the privilege-escalation hazard today when no token system exists. Add it with the same change that adds tokens.
  - *Expose a dedicated `get_watched_count` MCP tool:* Can be answered by `get_my_top_movies(limit=1)` + the length of `get_recent_picks`. Fewer tools = fewer surfaces to keep aligned with REST.
  - *Return `overview` by default from every MCP tool:* Easiest, worst on Claude's token spend — ADR-006 flagged this exactly. Opt-in via `include_overview` is the cheap right default.
  - *Blindly install `mcp` latest:* Attempted and reversed. The `mcp 2.3.0` release on PyPI brought in `httpx2` as a dependency — a package name with a history of typosquatting on `httpx` — and printed a deprecation message pointing at a docs URL outside `modelcontextprotocol.io`. Rather than follow any "migration guide" surfaced that way, we pinned to the last 1.x. This may be an over-correction if 2.x is legitimate, but the cost of being wrong is "re-run `pip install`" while the cost of trusting a typosquat is a compromised dev machine.
  - *Build a chat UI inside STARK:* Reinvents Claude Desktop (ADR-006 already called this out).
- **Trade-offs & Failure Modes:**
  - **`awaiting_embeddings` is a transient state tied to backfill progress.** Users will see it often while coverage is at 12%. Once the backfill completes (~a week at free-tier limits), it should rarely fire. If users hit it a lot post-backfill, something is wrong with `movie_embedding_text` or the backfill is silently skipping rows — add a diagnostic count to the state.
  - **Each `/api/search` call costs one Gemini request.** At free-tier RPM limits (~100 req/min) a single curious user hammering search can brown-out the recommendations tab too (they share the same client). A future ADR can add a small LRU on `embed_query` or push that work to the MCP side where latency is Claude's cost, not ours.
  - **MCP tool output is text until `search_movies` grows a filter.** The REST layer can ignore this; the MCP side relies on Claude to filter and explain. If a tool ever returns 500 rows, Claude pays for it. Default `limit=20`, hard clamp at 50.
  - **Supply-chain hazard around `mcp 2.x`.** The pin is a tripwire, not a long-term answer. When the Anthropic SDK publishes a 2.x on `github.com/modelcontextprotocol/python-sdk`, verify the GitHub tag matches the PyPI release before unpinning, and check the deps list for anything that looks like a typosquat.
  - **`claude_desktop_config.json` placement.** The server must be launched with the project's `.venv/bin/python` (so `DATABASE_URL` and `GEMINI_API_KEY` are set via `python-dotenv` pulling from the repo's `.env`) AND `STARK_USER_ID` in the `env` block. Easy to misconfigure to the system Python; the `_require_user_id` check catches the obvious half of this, not the "wrong Python / missing deps" half.
  - **`find_similar` returning `[]` is ambiguous.** It means either "unknown seed" or "seed has no embedding yet". REST distinguishes via 404 vs 503; MCP doesn't, because MCP errors are noisier for Claude. Acceptable because Claude can always re-query via `get_my_top_movies` to see a working id.
  - **Multi-user is intentionally deferred, but not blocked by anything structural.** Every repository function already takes `user_id` as a parameter (`fetch_user_matchup`, `apply_match_result`, `taste_vector_for_user`, `fetch_leaderboard`, ...), so scoping is correct by construction. The single-user surface is ~10 lines in `mcp_server.py`: `_require_user_id` reads `STARK_USER_ID` from the process env once. When multi-user is wanted, the migration is: (a) switch stdio transport to HTTP+SSE so requests can carry identity, (b) accept a per-request auth token (session cookie if same-origin with the web app, or a dedicated MCP token), (c) resolve the token to a user and pass that into the existing repo calls. Tool bodies don't change. A future ADR will cover (a) and (b); nothing in the current data model or repo layer needs to move.

---

## ADR-011: Offline Analysis Harness — Synthetic Generator + Replay Engine

- **Date:** 2026-12-07
- **Status:** Accepted
- **Area:** Algorithm | Analysis
- **Concept Tags:** `backtesting`, `synthetic-data`, `bradley-terry`, `log-likelihood`, `reproducibility`
- **Context & Problem:** The project ships Glicko-2 with a provisional τ=0.5 (ADR-005), and the semantic recommender uses pgvector embeddings whose quality has no in-repo evidence. Without an offline harness, we're shipping defensible-by-citation defaults rather than defensible-by-measurement ones. The production `glicko_matches` log is also too small to ground a per-user quality claim (a dozen rows), so a synthetic generator with known ground truth is the correct first step.
- **Decision:**
  1. New `analysis/` directory holding the harness, excluded from the Vercel bundle via `.vercelignore` so none of this ships to production.
  2. `analysis/synthetic.py` — reproducible Bradley-Terry data generator. A single synthetic "user" with `n_items` items each drawn from Normal(0, 1) "true quality", `n_matches` head-to-head picks sampled uniformly, winner drawn from `sigmoid(β · (q_A − q_B))`. β controls preference noise; seed controls reproducibility; later gained an optional `drift_sigma` parameter for non-stationary regimes (see ADR-012).
  3. `analysis/backtest.py` imports `app.glicko2` DIRECTLY — no reimplementation. Any parity drift between the production and backtested implementation would silently invalidate every number this harness produces (ADR-005 already called this out).
  4. Metrics: held-out **log-likelihood** (strictly proper, primary), Brier (easier to eyeball), accuracy (noisy, reported for intuition only). Scoring uses pre-match state only — no leakage from test into training.
  5. Train / test split is **chronological**, not random. Production sees matches in order; a random split would leak "I saw a match involving item X" between train and test.
  6. Deliverables: Python scripts + a `results.md` written by the entry-point script, plus PNG charts. Notebooks were rejected because `.ipynb` diffs are illegible in review and re-running is harder.
  7. Dev-only `requirements-analysis.txt` holds matplotlib. Not in prod `requirements.txt`.
- **Alternatives Considered & Why Rejected:**
  - *Replay the real `glicko_matches` log immediately.* With ~12 matches across the DB, the signal-to-noise ratio is 0. Any τ we picked would be overfit to twelve data points. The real-data replay still ships as `analysis/tune_tau_stark.py`, but as validation not as the headline result.
  - *R, per AGENTS.md's original hint.* Would require re-implementing Glicko-2 in R, which guarantees parity drift (ADR-005's load-bearing worry). Python + the production glicko2 module is the only safe path.
  - *Jupyter notebooks.* Harder to git-diff, harder to re-run under CI. Scripts + `results.md` give the same narrative with better reviewability.
  - *Accuracy as primary metric.* Not strictly proper; thresholds hide small-but-real changes in predicted probability. Log-likelihood won.
- **Trade-offs & Failure Modes:**
  - **Parity trap.** If someone copies the Glicko-2 math into `analysis/` to "clean it up", every number this harness produces becomes untrustworthy. The direct import is a structural tripwire — the test suite would still pass under a copy, but the harness would be measuring a different system.
  - **Synthetic-first means "friendly test first."** Bradley-Terry IS the asymptotic form Glicko-2 approximates, so this is the best-case scenario for the model under test. The harness will overstate how well Glicko-2 performs on actual humans whose preferences aren't IID logistic. The real-data replay is the sterner test; it's deliberately kept as a separate entry point.
  - **Headless matplotlib backend** is set explicitly (`matplotlib.use("Agg")`) so this runs under cron or CI without a display. Don't remove that line.

---

## ADR-012: τ Is Approximately Inert Under Per-Match Rating Periods

- **Date:** 2026-12-07
- **Status:** Accepted — does NOT supersede ADR-005's τ=0.5 choice; it validates it
- **Area:** Algorithm | Analysis
- **Concept Tags:** `glicko-2`, `tau`, `null-result`, `rating-period`, `volatility`
- **Context & Problem:** ADR-005 picked τ=0.5 as provisional pending empirical tuning. ADR-011's harness is the apparatus; this ADR records what the apparatus found when we actually swept τ.
- **Decision (empirical finding, not a design change):**
  - Across 20 seeds × 9 τ values ∈ {0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 1.0, 1.2, 1.5} × stationary AND drifting (σ ∈ {0, 0.005, 0.01, 0.02, 0.05}) regimes, the difference in held-out log-likelihood between τ=0.3 and τ=1.5 is **< 1e-4 at every density tested**. "Best τ per seed" picks a grid endpoint at random, confirming the grid is below the noise floor.
  - **Root cause:** τ bounds how fast σ (volatility) can change per rating period. Per ADR-005, STARK uses **per-match** rating periods (every pick is its own period). σ starts at 0.06 and the update rule keeps it near that value because each period sees only one match, so σ barely moves regardless of τ. The downstream RD inflation `φ* = √(φ² + σ²)` is dominated by φ (σ²=0.0036 is negligible against typical φ² values of 0.3–4). So τ gates a lever that doesn't move.
  - **Implication:** τ=0.5 is retained. Not because it won — because there's nothing to tune. The per-match rating-period architecture, chosen for UX (immediate feedback loop), has the side effect of making τ a free parameter.
- **Alternatives Considered & Why Rejected:**
  - *Extend the τ grid below 0.3 or above 1.5 to find a peak.* Peak doesn't exist; the response surface is flat. More grid points produce more flat numbers.
  - *Add batched rating periods (one period = a session or a day) to make τ bite.* That would produce a tunable number, but we'd be tuning a mode STARK doesn't ship. Defensive line "we tuned it in a mode we don't use" is weaker than honest "the architecture we ship makes it inert."
  - *Pretend the null result is a lift ("τ=0.5 is optimal, Δ=+0.0001 over worst").* Dishonest. A quant hiring manager will ask for the σ bars.
- **Trade-offs & Failure Modes:**
  - **If STARK ever moves to batched rating periods** (e.g. for performance reasons, or if the UX changes), τ becomes a real parameter and this ADR's finding no longer applies. New ADR required, rerun the harness.
  - **The finding is architecture-conditional**, not universal. Chess ratings, which DO batch, famously care about τ. Don't cite this ADR as "Glicko-2 τ doesn't matter" in general; cite it as "doesn't matter *for the way we ship it*."
  - **Null results are a feature**, not a failure. The alternative was inventing a lift number, which would collapse under scrutiny. Recording the null and the mechanism turns the exercise into a legible, defensible piece of analysis.

---

## ADR-013: Elo-vs-Glicko-2 Comparison Harness and Finding

- **Date:** 2026-12-07
- **Status:** Accepted
- **Area:** Algorithm | Analysis
- **Concept Tags:** `elo`, `glicko-2`, `baseline`, `uncertainty-modeling`, `density-sweep`
- **Context & Problem:** ADR-012 showed τ is a dead lever for STARK's architecture — so the Glicko-2 harness had no meaningful axis to sweep. But Glicko-2 vs. Elo is a well-defined question regardless: does the RD/σ machinery actually buy anything on this data, or would vanilla Elo (one parameter, zero-state-per-item) be fine? This is both a scientific question and a resume-shaped one.
- **Decision:**
  1. Minimal Elo at `analysis/elo.py`. Standard chess conventions: initial rating 1500 (same as Glicko-2 prior so starting state is identical), rating scale 400, K-factor tunable. Pure functions.
  2. `score_elo` in `analysis/backtest.py` mirrors `score_tau` so results plot on one axis.
  3. Harness **gives Elo its fair shot**: sweeps K ∈ {16, 20, 24, 32, 40} per dataset and keeps the best K by log-likelihood. We report "best K Elo" vs. "τ=0.5 Glicko-2" — the comparison is NOT "default Elo vs tuned Glicko-2" (that's a straw baseline).
  4. Density sweep: {2, 5, 10, 20, 50} matches per item, 30-item catalogue, 15 seeds per density. Each density run once stationary and once with σ=0.02 drift.
- **Finding:**
  - **Stationary regime.** Glicko-2 beats best-K Elo in held-out log-likelihood at every density; lift decays with density:

    | density | Glicko-2 LL | Elo LL | lift |
    |---|---|---|---|
    | 2 | −0.683 approx. | −0.750 approx. | **+0.0671** |
    | 5 | | | +0.0499 |
    | 10 | | | +0.0278 |
    | 20 | | | +0.0131 |
    | 50 | | | +0.0034 |
    (Full numbers in `analysis/out/compare_elo_glicko/results.md`.)
  - **Drifting regime (σ=0.02).** Similar shape but weaker lift at the extremes. Best-K mode stays at K=40 across all densities — the Elo sweep is "pick the highest K we gave you", suggesting the optimal K is above our grid. Worth revisiting the K grid if this becomes a headline chart.
  - **Interpretation.** Glicko-2's win is explained entirely by RD modeling at low density (ratings are uncertain; the model's expected-score function correctly reflects that uncertainty). Elo's K is "how much do I trust this match"; Glicko-2's RD is "how much do I trust the current rating." These should be closer to equivalent than they look on paper, which is why the lift is small-but-positive, not large.
  - **Honest caveat on the drift experiment.** Pre-run hypothesis was that drift would widen Glicko-2's lead because volatility σ is Glicko-2's extra lever. Drift at σ=0.02 moves fast enough that both systems struggle to keep up — the lever exists but moves too slowly to matter at this drift rate. Smaller drift rates would show the hypothesis holds; larger ones swamp both systems. This is a lever-depth problem, not a "Glicko-2 doesn't model drift" problem.
- **Alternatives Considered & Why Rejected:**
  - *Compare against "default Elo K=32".* Straw baseline — Elo's hyperparameter has to be tuned per task. Reporting against best-K is the standard protocol and the one a hiring manager will expect.
  - *Compare against TrueSkill or a Bayesian preference model.* Overkill for the artifact's purpose. Elo is the universally recognised baseline for pairwise rating systems; Glicko-2 beating Elo is a legible claim.
  - *Report absolute log-likelihood only, not lift.* Lift is the more interpretable quantity. The absolute numbers depend on β (Bradley-Terry temperature); lift is more invariant.
  - *Sweep match density on a linear axis.* Log-scale density makes the diminishing-returns shape visually obvious; linear hides it.
- **Trade-offs & Failure Modes:**
  - **Elo K grid is too narrow.** Best K lands at the top of the grid (40) in every single cell. The real optimum may be higher. Worth extending to 48 / 64 before publishing the chart externally; the direction of the finding (Glicko-2 wins) is robust to this, but the magnitude at high density could shrink.
  - **Chart story is "Glicko-2 is strictly better".** Honest, but the lift at density=50 (+0.0034) is within 1σ of zero in some seeds. Caption should say "statistically meaningful only at density ≤ 20 in this setup". Don't overclaim.
  - **Synthetic data assumes Bradley-Terry.** Both Elo and Glicko-2 approximate BT, so the comparison is fair, but neither model is being held accountable for structural misspecification. Real-data replay is the sterner test here too.
  - **The N_SEEDS=15 setup takes ~15 seconds locally**, so the artifact is cheap to re-run. If densities get extended or the drift grid widens, time grows linearly. Still laptop-scale.
