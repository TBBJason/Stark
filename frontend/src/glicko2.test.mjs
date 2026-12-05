/**
 * Self-test for src/glicko2.js using Glickman's 2013 worked example.
 *
 *   Player:   r=1500, RD=200, σ=0.06, τ=0.5
 *   Opp 1:    r=1400, RD=30   → score 1 (win)
 *   Opp 2:    r=1550, RD=100  → score 0 (loss)
 *   Opp 3:    r=1700, RD=300  → score 0 (loss)
 *
 * Expected after one period:
 *   r' ≈ 1464.06, RD' ≈ 151.52, σ' ≈ 0.05999
 *
 * Run: `node src/glicko2.test.mjs` from inside frontend/.
 */

import { updateRatingPeriod } from './glicko2.js'

function approxEqual(actual, expected, tolerance, label) {
  if (Math.abs(actual - expected) > tolerance) {
    console.error(
      `FAIL ${label}: expected ${expected} ± ${tolerance}, got ${actual}`,
    )
    process.exit(1)
  }
  console.log(`PASS ${label}: ${actual.toFixed(5)} ≈ ${expected}`)
}

const player = { rating: 1500, rd: 200, volatility: 0.06 }
const results = [
  { opponent: { rating: 1400, rd: 30, volatility: 0.06 }, score: 1 },
  { opponent: { rating: 1550, rd: 100, volatility: 0.06 }, score: 0 },
  { opponent: { rating: 1700, rd: 300, volatility: 0.06 }, score: 0 },
]

const updated = updateRatingPeriod(player, results, 0.5)

approxEqual(updated.rating, 1464.06, 0.01, 'rating')
approxEqual(updated.rd, 151.52, 0.01, 'rd')
approxEqual(updated.volatility, 0.05999, 0.0001, 'volatility')

console.log('\nAll Glicko-2 reference checks passed.')
