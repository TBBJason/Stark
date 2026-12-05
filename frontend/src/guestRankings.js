/**
 * Client-side persistence for the guest (unauthenticated) ranking flow.
 *
 * A visitor lands on `/`, picks winners between random pairs, and sees their
 * personal leaderboard — all without signing in. State is kept in
 * localStorage; signing up later can optionally replay it server-side.
 *
 * Schema (localStorage key `stark:guest:v1`):
 *   {
 *     ratings: {
 *       [movieId]: {
 *         rating, rd, volatility,          // Glicko-2 state
 *         wins, losses,                     // UI counters
 *         meta: { title, release_year, poster_path, genres }
 *       }
 *     },
 *     matches: [                            // append-only log; needed for
 *       {                                   // signup migration (M4)
 *         a: movieId, b: movieId,
 *         winner: 'a' | 'b',
 *         ts: number                        // Date.now()
 *       }
 *     ]
 *   }
 *
 * Why store the match log in addition to the live ratings? Replaying the
 * matches server-side on signup regenerates both the final Glicko-2 state
 * AND populates `glicko_matches` with pre/post snapshots — the same shape a
 * signed-in user would have produced.
 */

import {
  conservativeScore,
  newRating,
  updatePair,
} from './glicko2.js'

const STORAGE_KEY = 'stark:guest:v1'

function emptyState() {
  return { ratings: {}, matches: [] }
}

export function loadGuestState() {
  if (typeof window === 'undefined') return emptyState()
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY)
    if (!raw) return emptyState()
    const parsed = JSON.parse(raw)
    if (!parsed || typeof parsed !== 'object') return emptyState()
    return {
      ratings: parsed.ratings ?? {},
      matches: Array.isArray(parsed.matches) ? parsed.matches : [],
    }
  } catch {
    return emptyState()
  }
}

export function saveGuestState(state) {
  if (typeof window === 'undefined') return
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(state))
  } catch {
    // Quota exceeded or storage disabled — ignore; the session continues
    // in memory and the user simply loses state on refresh.
  }
}

export function clearGuestState() {
  if (typeof window === 'undefined') return
  try {
    window.localStorage.removeItem(STORAGE_KEY)
  } catch {
    // ignore
  }
}

function metaFor(movie) {
  return {
    title: movie.title,
    release_year: movie.release_year ?? null,
    poster_path: movie.poster_path ?? null,
    genres: Array.isArray(movie.genres) ? movie.genres : [],
  }
}

function ensureEntry(state, movie) {
  const existing = state.ratings[movie.id]
  if (existing) {
    // Refresh meta in case the TMDB record changed since the last pick.
    existing.meta = metaFor(movie)
    return existing
  }
  const entry = {
    ...newRating(),
    wins: 0,
    losses: 0,
    meta: metaFor(movie),
  }
  state.ratings[movie.id] = entry
  return entry
}

/**
 * Record one pairwise pick and return the updated state + rating deltas,
 * so the caller can drive the win/loss animation (see
 * project-win-loss-animation memory).
 *
 * `prev` is NOT mutated — a fresh state object is returned.
 */
export function recordPick(prev, winnerMovie, loserMovie) {
  // Shallow-clone top-level + ratings so React re-renders see new refs.
  const state = {
    ratings: { ...prev.ratings },
    matches: prev.matches,
  }

  const winnerBefore = { ...ensureEntry(state, winnerMovie) }
  const loserBefore = { ...ensureEntry(state, loserMovie) }

  const { player: winnerAfter, opponent: loserAfter } = updatePair(
    winnerBefore,
    loserBefore,
    1,
  )

  state.ratings[winnerMovie.id] = {
    ...winnerAfter,
    wins: winnerBefore.wins + 1,
    losses: winnerBefore.losses,
    meta: winnerBefore.meta,
  }
  state.ratings[loserMovie.id] = {
    ...loserAfter,
    wins: loserBefore.wins,
    losses: loserBefore.losses + 1,
    meta: loserBefore.meta,
  }

  state.matches = [
    ...prev.matches,
    { a: winnerMovie.id, b: loserMovie.id, winner: 'a', ts: Date.now() },
  ]

  return {
    state,
    deltas: {
      winner: {
        movieId: winnerMovie.id,
        ratingBefore: winnerBefore.rating,
        ratingAfter: state.ratings[winnerMovie.id].rating,
      },
      loser: {
        movieId: loserMovie.id,
        ratingBefore: loserBefore.rating,
        ratingAfter: state.ratings[loserMovie.id].rating,
      },
    },
  }
}

/**
 * Return the leaderboard: movies this guest has ranked, sorted by
 * conservative score (r − 2·RD) descending. This matches the backend's
 * `ix_user_movies_user_conservative_score` index so the same rules apply.
 */
export function leaderboard(state) {
  return Object.entries(state.ratings)
    .map(([id, entry]) => ({
      id: Number(id),
      ...entry.meta,
      rating: entry.rating,
      rd: entry.rd,
      wins: entry.wins,
      losses: entry.losses,
      score: conservativeScore(entry),
    }))
    .sort((a, b) => b.score - a.score)
}
