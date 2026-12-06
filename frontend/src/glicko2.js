/**
 * Glicko-2 rating system (Glickman, 2013) in plain JavaScript.
 *
 * Mirrors what the STARK backend will do when it lands, so the guest
 * (unauthenticated) ranking flow produces the same ratings as the signed-in
 * one. Pure functions, no state, no React — safe to import from anywhere.
 *
 * All exported functions operate on `Rating` objects of the shape
 *   { rating: number, rd: number, volatility: number }
 * where `rating` and `rd` are on the human-readable Glicko scale
 * (mean 1500, initial RD 350). Internally we convert to the Glicko-2 scale
 * (µ, φ) for the update and back out again.
 *
 * System constant τ controls how much the volatility σ is allowed to move
 * each period. Glickman recommends 0.3–1.2; 0.5 is a middle-of-the-road
 * default. See ADR-004 in DECISIONS.md.
 */

export const GLICKO2_SCALE = 173.7178

export const DEFAULT_RATING = 1500
export const DEFAULT_RD = 350
export const DEFAULT_VOLATILITY = 0.06
export const DEFAULT_TAU = 0.5

/**
 * Convergence tolerance for the Illinois-method volatility iteration.
 * Glickman uses 1e-6 in his worked example; we match.
 */
const CONVERGENCE_TOLERANCE = 1e-6

/** A fresh rating for a movie that has never been compared. */
export function newRating() {
  return {
    rating: DEFAULT_RATING,
    rd: DEFAULT_RD,
    volatility: DEFAULT_VOLATILITY,
  }
}

/** Convert a human-scale rating to Glicko-2 internal (µ, φ). */
function toGlicko2Scale({ rating, rd }) {
  return {
    mu: (rating - DEFAULT_RATING) / GLICKO2_SCALE,
    phi: rd / GLICKO2_SCALE,
  }
}

/** Convert a Glicko-2 internal (µ, φ) back to the human scale. */
function fromGlicko2Scale(mu, phi) {
  return {
    rating: GLICKO2_SCALE * mu + DEFAULT_RATING,
    rd: GLICKO2_SCALE * phi,
  }
}

/** g(φ) from Glickman 2013, step 3. */
function g(phi) {
  return 1 / Math.sqrt(1 + (3 * phi * phi) / (Math.PI * Math.PI))
}

/** Expected score E(µ, µⱼ, φⱼ) from Glickman 2013, step 3. */
function E(mu, muJ, phiJ) {
  return 1 / (1 + Math.exp(-g(phiJ) * (mu - muJ)))
}

/**
 * Solve for new volatility σ' using the Illinois algorithm (Glickman 2013,
 * step 5). `delta`, `v`, `phi`, `sigma`, `tau` are on the Glicko-2 scale.
 */
function updateVolatility(sigma, phi, v, delta, tau) {
  const a = Math.log(sigma * sigma)

  const f = (x) => {
    const ex = Math.exp(x)
    const num = ex * (delta * delta - phi * phi - v - ex)
    const den = 2 * Math.pow(phi * phi + v + ex, 2)
    return num / den - (x - a) / (tau * tau)
  }

  let A = a
  let B
  if (delta * delta > phi * phi + v) {
    B = Math.log(delta * delta - phi * phi - v)
  } else {
    let k = 1
    while (f(a - k * tau) < 0) k += 1
    B = a - k * tau
  }

  let fA = f(A)
  let fB = f(B)
  while (Math.abs(B - A) > CONVERGENCE_TOLERANCE) {
    const C = A + ((A - B) * fA) / (fB - fA)
    const fC = f(C)
    if (fC * fB <= 0) {
      A = B
      fA = fB
    } else {
      fA = fA / 2
    }
    B = C
    fB = fC
  }

  return Math.exp(A / 2)
}

/**
 * Apply a rating period of `results` to `player`.
 *
 * `results`: array of `{ opponent: Rating, score: 1 | 0 | 0.5 }`.
 *   - 1 = player beat opponent
 *   - 0 = player lost to opponent
 *   - 0.5 = draw
 *
 * Returns the updated `{ rating, rd, volatility }`. The input is not mutated.
 *
 * If `results` is empty, we still apply step 6 — RD grows toward 350 by
 * `sqrt(φ² + σ²)` to reflect that the player sat out a period.
 */
export function updateRatingPeriod(player, results, tau = DEFAULT_TAU) {
  const { mu, phi } = toGlicko2Scale(player)
  const sigma = player.volatility

  if (results.length === 0) {
    const newPhi = Math.sqrt(phi * phi + sigma * sigma)
    const { rating, rd } = fromGlicko2Scale(mu, newPhi)
    return { rating, rd, volatility: sigma }
  }

  // Step 3: compute v (estimated variance).
  let vInverse = 0
  for (const { opponent } of results) {
    const { mu: muJ, phi: phiJ } = toGlicko2Scale(opponent)
    const gJ = g(phiJ)
    const eJ = E(mu, muJ, phiJ)
    vInverse += gJ * gJ * eJ * (1 - eJ)
  }
  const v = 1 / vInverse

  // Step 4: compute Δ (estimated rating improvement, pre-shrinkage).
  let deltaSum = 0
  for (const { opponent, score } of results) {
    const { mu: muJ, phi: phiJ } = toGlicko2Scale(opponent)
    deltaSum += g(phiJ) * (score - E(mu, muJ, phiJ))
  }
  const delta = v * deltaSum

  // Step 5: new volatility σ' via Illinois iteration.
  const newSigma = updateVolatility(sigma, phi, v, delta, tau)

  // Step 6: pre-period RD (φ*) accounts for volatility drift.
  const phiStar = Math.sqrt(phi * phi + newSigma * newSigma)

  // Step 7: new φ' and µ'.
  const newPhi = 1 / Math.sqrt(1 / (phiStar * phiStar) + 1 / v)
  const newMu = mu + newPhi * newPhi * deltaSum

  const { rating, rd } = fromGlicko2Scale(newMu, newPhi)
  return { rating, rd, volatility: newSigma }
}

/**
 * Convenience wrapper for a single head-to-head match — the shape the
 * STARK Rank tab will call on every pick. Returns BOTH new ratings so the
 * caller can update both movies in one shot.
 *
 * `score` is from the player's perspective (1 = player won, 0 = lost,
 * 0.5 = draw). The opponent's symmetric score is handled internally.
 */
export function updatePair(player, opponent, score, tau = DEFAULT_TAU) {
  const newPlayer = updateRatingPeriod(
    player,
    [{ opponent, score }],
    tau,
  )
  const newOpponent = updateRatingPeriod(
    opponent,
    [{ opponent: player, score: 1 - score }],
    tau,
  )
  return { player: newPlayer, opponent: newOpponent }
}

/**
 * Conservative score r − 2·RD. Lower ~95% credible bound used by the
 * backend for `user_movies.conservative_score` and the personal
 * leaderboard. We compute it identically on the client so guest rankings
 * sort the same way.
 */
export function conservativeScore({ rating, rd }) {
  return rating - 2 * rd
}
