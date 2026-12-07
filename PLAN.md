# STARK — Roadmap

Everything that's been scoped but not built. Grouped by the ranking in
the Tier 1 / Tier 2 conversation from 2026-12-06. Each item is written
to be picked up later without re-deriving the rationale.

Status vocabulary:
- **open** — no code; scoped only.
- **wip** — some code exists.
- **done** — shipped; listed here only so this file is a map.

---

## Tier 1 — Highest resume-signal analytical work

### 1. Backtest + Elo-vs-Glicko-2 comparison
**Status:** done. See `analysis/`, ADRs 011–013. Headline: Glicko-2
beats best-K Elo by +0.067 held-out log-likelihood at 2 matches/item,
converging to parity at 50. τ-tuning produced a documented null
result (per-match rating periods render τ inert).

### 2. Active-learning matchup selection
**Status:** open.

**Goal.** Replace random pair sampling in `app/repositories/user_matches.py`
with an information-theoretic sampler that picks the pair whose outcome
is most informative about the ranking. Should measurably reduce
matches-to-convergence vs. random.

**Why it matters.** Random sampling wastes picks on pairs where the
outcome is nearly certain under current ratings. An active-learning
sampler focuses on contested pairs, which is exactly where each match
updates the posterior most.

**Candidate approaches.**
- **Entropy-maximizing**: pick the pair (A, B) with P(A beats B) closest
  to 0.5 under current Glicko-2 state (combined RD included). Cheap
  O(n²) scan per request; fine while catalogues stay in the hundreds.
- **Thompson sampling**: sample a single rating per item from its
  posterior, pick the pair with the closest sampled ratings. Explores
  more aggressively than entropy-maxing.
- **Information-gain (expected KL)**: full Bayesian — compute expected
  posterior KL divergence per candidate pair, pick the argmax. Overkill
  at this scale; keep as a stretch if the simpler samplers plateau.

**Measurable outcome.**
Run the existing backtest harness with the sampler in the loop (replace
uniform sampling in `analysis/synthetic.py` with the proposed sampler).
Report "matches needed to reach Kendall-τ correlation ≥ 0.9 against the
true quality ranking" — lower is better. Expect ~30-50% reduction vs.
random based on published active-learning results on pairwise ranking.

**Implementation notes.**
- Interference with the 72h cooldown: active sampler should filter
  cooldown pairs first, then pick the most-informative remaining pair.
  If all informative pairs are on cooldown, fall back to the first
  non-cooldown pair.
- Keep random sampling as an opt-in mode so the backtest can compare
  both on identical seeds.

**Dependencies.** None. Can be built independently of the rest of this list.

### 3. Recommendation hit-rate evaluation
**Status:** open.

**Goal.** Measure whether `/api/recommendations` actually surfaces
movies the user would pick next.

**Protocol.**
- Per user with ≥ N held-out catalogue additions: build the taste
  vector on the first (catalogue − k) entries, request top-20 recs,
  check whether the held-out k appear in the recommended list.
- Metrics: **precision@k** (did any of the top-k match a held-out add?),
  **recall@k** (fraction of held-out adds recovered), **NDCG@k**
  (weighted by rank position; standard for recsys evals).

**Measurable outcome.**
A single `analysis/eval_recs.py` script that writes precision@5, @10,
@20 and NDCG@10 per user, plus the micro-average across users.

**Why it matters.**
ADR-006 shipped the recommendation endpoint without a measurement of
whether it works. The taste-vector-weighted-by-conservative-score
heuristic is reasonable but unvalidated. A hit-rate number is the
honest answer to "do the recs actually help?"

**Dependencies.**
Needs real catalogue additions beyond the first rating — ideally each
user with 20+ catalogue entries and some added after they'd already
rated some. The current DB has one or two users at that threshold;
usable, but the number stabilises only after more users come in.

---

## Tier 2 — Secondary polish

### 4. PCA on movie embeddings
**Status:** open.

**Goal.** Project the 1536-dim Gemini embeddings into 2D with PCA,
label interpretable clusters by hand, and publish a chart in the
README.

**Why it matters.**
Doubles as a visualization and as evidence that the embedding space
captures semantic structure. Hiring managers recognize "PCA with
interpretability" as a signal of care.

**Deliverables.**
- `analysis/embed_pca.py` — load all embedded movies, fit PCA, write a
  scatter plot with color-coded genres.
- Short write-up: variance explained by first N components, 3–5
  hand-labeled factors ("dark thriller axis", "family / animation
  cluster", etc.).

**Caveats to acknowledge.**
Running PCA on pre-trained embeddings is not novel. The interesting
work is **what you say about the factors** — which named clusters
emerge, how they align with TMDB genres, where they diverge.

### 5. Clustering for taste neighborhoods
**Status:** open.

**Goal.** Group movies into "taste neighborhoods" via HDBSCAN or
k-means on the embeddings; use the clusters to label the recommendation
output ("more from this cluster" / "step outside your usual").

**Why it matters.**
Gives recommendations a legible why ("you liked X in cluster N;
here's cluster N's unwatched entries"). Also enables the
exploration-vs-exploitation story in product UI.

**Approach.**
- Pick k with silhouette score on a holdout sample.
- Store cluster labels in a new `movies.cluster_id` column (migration
  required) OR compute at query time in the retrieval repository.
  Column + batch recompute wins on query latency; compute-at-query
  wins on being easy to rerun after an embedding model switch.

### 6. LLM-as-judge eval for MCP tools
**Status:** open.

**Goal.** Measure whether the MCP tools actually help Claude recommend
better movies than a bare conversation would.

**Approach.**
- Hand-label 20–30 "user wants X" prompts with ideal movie sets.
- Run Claude Desktop twice: once with STARK MCP tools, once without.
- LLM-as-judge (another Claude session) scores the two outputs for
  overlap with the ideal set.

**Why it matters.**
MCP shipped on a theory ("structured retrieval helps the model");
this measures the theory. Even a null result is defensible — it tells
future-you whether the MCP server is pulling weight.

**Dependencies.**
Needs the MCP server to be reliably launchable from Claude Desktop
(ADR-010 noted the first-launch config step). If MCP never ends up
being the delivery surface, skip this and go straight to a REST-side
eval.

---

## Operational follow-ups (not resume work)

These are product / infra tasks that aren't about analysis but came up
during the build and are worth doing before the project is handed to
more users.

- **Finish embedding backfill.** 900 / 7267 movies embedded; the
  remaining ~6,400 are mostly pre-2023 titles. Blocks recommendations
  for anyone whose catalogue skews older. Rate-limited at ~1000/day on
  free tier so it's a multi-day drip; one re-run of
  `python api.py --backfill-embeddings` per day until done.
- **Re-enable the semantic supplement in catalogue search.** Currently
  disabled via `semantic_supplement = False` (see
  `app/repositories/catalogue.py`). Right fix: hard 2s timeout on the
  embed call, in-process LRU cache keyed on the query, fire only when
  title matches == 0.
- **Rate limiting on auth endpoints.** ADR-008 deferred this. For
  friends-test scale it's fine; before public signup it's a brute-force
  target. Simplest path: a `login_attempts` table keyed on
  (email, IP, 15-min bucket) with a count check in the login handler.
- **Password reset + email verification.** ADR-008 deferred both.
  Needs an email sender (Resend or Postmark) and a short-lived JWT for
  the reset link. Separately, add session revocation on password
  change so an attacker with the old password doesn't keep a valid
  cookie.
- **Multi-user MCP server.** ADR-010 documented that the stdio +
  STARK_USER_ID design is single-user. Multi-user needs HTTP+SSE
  transport and per-request auth. Not blocked by anything in the data
  model — repository functions already take `user_id` as a parameter.
- **Vercel vs the two-service split.** `vercel.json`'s `services`
  block created separate `backend` and `frontend` projects which also
  gave rise to a prior cookie-origin headache. Consolidating into one
  project with the classic `builds` + `rewrites` schema would be a
  cleanup; current state works for the friends test.
- **Unused `release_year` import / dead variables in `App.jsx`.**
  Pre-existing lint errors on `totalMovies`, `watchedCount`, and an
  effect-side setState warning. Minor; clean up on the next
  frontend pass.

---

## Notes to self

- Every item here should either have a measurable outcome or an
  honest "this is decorative; here's why it's still worth doing."
- Resist adding items without an outcome. The project already has the
  inverse problem — a pile of decided-but-undocumented ideas — and
  this file is supposed to shrink that pile, not grow it.
- When something lands, move it to `done` here and write the ADR the
  same day; don't let decisions outrun the log.
