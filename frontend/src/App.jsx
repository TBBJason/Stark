import { useState, useEffect, useCallback } from 'react'
import {
  clearGuestState,
  leaderboard as guestLeaderboard,
  loadGuestState,
  recordPick,
  saveGuestState,
} from './guestRankings.js'

const PAGE_SIZE = 24

function EclipseMark({ className = 'w-6 h-6' }) {
  return (
    <svg viewBox="0 0 32 32" fill="none" className={className} aria-hidden="true">
      <circle cx="16" cy="16" r="11" stroke="#38BDF8" strokeOpacity="0.45" strokeWidth="1" transform="translate(-0.75 0)" />
      <circle cx="16" cy="16" r="11" stroke="#F43F5E" strokeOpacity="0.45" strokeWidth="1" transform="translate(0.75 0)" />
      <circle cx="16" cy="16" r="11" stroke="#F3F1EC" strokeWidth="1.25" />
      <circle cx="16" cy="16" r="3.5" fill="#F3F1EC" />
    </svg>
  )
}

function OrbitBackdrop() {
  return (
    <div className="pointer-events-none absolute inset-x-0 -top-12 flex justify-center overflow-hidden opacity-75">
      <svg viewBox="0 0 600 600" className="w-[460px] h-[460px] sm:w-[620px] sm:h-[620px]" fill="none">
        <circle cx="298" cy="300" r="220" stroke="#38BDF8" strokeOpacity="0.14" strokeWidth="1" />
        <circle cx="302" cy="300" r="220" stroke="#F43F5E" strokeOpacity="0.14" strokeWidth="1" />
        <circle cx="300" cy="300" r="220" stroke="#F3F1EC" strokeOpacity="0.12" strokeWidth="1" />

        <g className="origin-center animate-orbit" style={{ transformOrigin: '300px 300px' }}>
          <circle
            cx="300"
            cy="300"
            r="165"
            stroke="#F3F1EC"
            strokeOpacity="0.16"
            strokeWidth="1"
            strokeDasharray="3 9"
          />
          <circle cx="465" cy="300" r="2.5" fill="#38BDF8" fillOpacity="0.7" />
          <circle cx="135" cy="300" r="2.5" fill="#F43F5E" fillOpacity="0.7" />
        </g>

        <g className="origin-center animate-orbit-reverse" style={{ transformOrigin: '300px 300px' }}>
          <ellipse
            cx="300"
            cy="300"
            rx="112"
            ry="104"
            stroke="#F59E0B"
            strokeOpacity="0.18"
            strokeWidth="1"
          />
        </g>

        <circle cx="300" cy="300" r="44" stroke="#F3F1EC" strokeOpacity="0.18" strokeWidth="1" />
      </svg>
    </div>
  )
}

export default function App() {
  const [view, setView] = useState('landing') // 'landing' | 'login' | 'signup' | 'dashboard'
  const [dashTab, setDashTab] = useState('catalogue') // 'catalogue' | 'rank' | 'recommendations'
  const [email, setEmail] = useState('')
  const [userName, setUserName] = useState('')
  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [user, setUser] = useState(null)

  // Catalogue / archive state
  const [movies, setMovies] = useState([])
  const [genres, setGenres] = useState([])
  const [page, setPage] = useState(1)
  const [totalPages, setTotalPages] = useState(1)
  const [totalMovies, setTotalMovies] = useState(0)
  const [watchedCount, setWatchedCount] = useState(0)
  const [catalogLoading, setCatalogLoading] = useState(false)

  const [searchInput, setSearchInput] = useState('')
  const [debouncedSearch, setDebouncedSearch] = useState('')
  const [selectedGenre, setSelectedGenre] = useState('all')
  const [watchFilter, setWatchFilter] = useState('all') // 'all' | 'watched' | 'unwatched'
  const [togglingMovieId, setTogglingMovieId] = useState(null)

  // Rank state (signed-in)
  const [matchup, setMatchup] = useState(null)
  const [matchLoading, setMatchLoading] = useState(false)
  const [submittingChoice, setSubmittingChoice] = useState(false)
  // Delta captured from /api/matchup/submit so the rank UI can flash
  // winner/loser cards with their rating change — mirrors the guest flow.
  const [rankDelta, setRankDelta] = useState(null)
  // Leaderboard (user's catalogue sorted by conservative_score) for the
  // Favourites panel below the matchup cards.
  const [leaderboard, setLeaderboard] = useState([])
  const [leaderboardLoading, setLeaderboardLoading] = useState(false)
  // 503 reason from /api/matchup — used to show "add films first" prompt.
  const [rankEmptyReason, setRankEmptyReason] = useState(null)

  // Recommendations state
  const [recommendations, setRecommendations] = useState([])
  const [recommendationsLoading, setRecommendationsLoading] = useState(false)

  // Guest ranking state — unauthenticated, localStorage-backed
  const [guestState, setGuestState] = useState(() => loadGuestState())
  const [guestPool, setGuestPool] = useState([]) // curated 20-movie showcase
  const [guestMatchup, setGuestMatchup] = useState(null)
  const [guestMatchLoading, setGuestMatchLoading] = useState(false)
  const [guestDelta, setGuestDelta] = useState(null) // last pick's rating deltas for the animation
  const [migratePrompt, setMigratePrompt] = useState(false)
  const [expandedRow, setExpandedRow] = useState(null) // movie id of inline-expanded leaderboard row

  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearch(searchInput.trim())
      setPage(1)
    }, 300)
    return () => clearTimeout(timer)
  }, [searchInput])

  useEffect(() => {
    fetch('/api/genres')
      .then((res) => (res.ok ? res.json() : []))
      .then((data) => setGenres(Array.isArray(data) ? data : data.genres || []))
      .catch(() => {})
  }, [])

  const fetchMovies = useCallback(
    async ({
      targetPage = 1,
      search = '',
      genre = 'all',
      status = 'all',
      isPreview = false,
    } = {}) => {
      const params = new URLSearchParams({
        page: String(isPreview ? 1 : targetPage),
        page_size: String(isPreview ? 6 : PAGE_SIZE),
      })

      if (!isPreview) {
        if (search) params.set('q', search)
        if (genre && genre !== 'all') params.set('genre', String(genre))
        if (status && status !== 'all') params.set('status', status)
      }

      setCatalogLoading(true)
      try {
        const res = await fetch(`/api/movies?${params.toString()}`, {
          credentials: 'include',
        })
        if (!res.ok) return
        const data = await res.json()

        if (Array.isArray(data)) {
          setMovies(data)
          setTotalMovies(data.length)
          setTotalPages(1)
        } else {
          setMovies(data.items || data.movies || [])
          setTotalMovies(data.total ?? 0)
          setTotalPages(Math.max(1, data.total_pages ?? Math.ceil((data.total ?? 0) / PAGE_SIZE)))
          if (typeof data.watched_count === 'number') {
            setWatchedCount(data.watched_count)
          }
        }
      } catch {
        // Backend not connected yet
      } finally {
        setCatalogLoading(false)
      }
    },
    []
  )

  const fetchMatchup = useCallback(async () => {
    setMatchLoading(true)
    try {
      const res = await fetch('/api/matchup', { credentials: 'include' })
      if (!res.ok) {
        setMatchup(null)
        if (res.status === 503) {
          const body = await res.json().catch(() => ({}))
          setRankEmptyReason(body?.detail || 'Add films to your catalogue first.')
        }
        return
      }
      setRankEmptyReason(null)
      const data = await res.json()
      if (data.movie_a && data.movie_b) {
        setMatchup({ movie_a: data.movie_a, movie_b: data.movie_b })
      } else {
        setMatchup(null)
      }
    } catch {
      setMatchup(null)
    } finally {
      setMatchLoading(false)
    }
  }, [])

  // Pick two distinct movies from `pool`, biased against reusing the last
  // shown pair. Deterministic enough that back-to-back repeats are rare.
  const pickPairFromPool = useCallback((pool, lastPair) => {
    if (!pool || pool.length < 2) return null
    const lastIds = new Set(
      lastPair ? [lastPair.movie_a.id, lastPair.movie_b.id] : [],
    )
    for (let attempt = 0; attempt < 6; attempt += 1) {
      const a = pool[Math.floor(Math.random() * pool.length)]
      const b = pool[Math.floor(Math.random() * pool.length)]
      if (a.id === b.id) continue
      if (lastIds.has(a.id) && lastIds.has(b.id)) continue
      return { movie_a: a, movie_b: b }
    }
    // Fallback: ignore the "no repeats" constraint after too many retries.
    const a = pool[0]
    const b = pool.find((m) => m.id !== a.id)
    return b ? { movie_a: a, movie_b: b } : null
  }, [])

  const loadGuestPool = useCallback(async () => {
    setGuestMatchLoading(true)
    try {
      const res = await fetch('/api/matchup/showcase')
      if (!res.ok) {
        setGuestPool([])
        setGuestMatchup(null)
        return
      }
      const pool = await res.json()
      setGuestPool(pool)
      setGuestMatchup(pickPairFromPool(pool, null))
    } catch {
      setGuestPool([])
      setGuestMatchup(null)
    } finally {
      setGuestMatchLoading(false)
    }
  }, [pickPairFromPool])

  const nextGuestPair = useCallback(() => {
    setGuestMatchup((prev) => pickPairFromPool(guestPool, prev))
  }, [guestPool, pickPairFromPool])

  const handleGuestPick = useCallback(
    (winner, loser) => {
      const { state, deltas } = recordPick(guestState, winner, loser)
      setGuestState(state)
      saveGuestState(state)
      setGuestDelta(deltas)
      // Advance to the next pair; a short visual pause keeps the animation visible.
      nextGuestPair()
      window.setTimeout(() => setGuestDelta(null), 900)
    },
    [guestState, nextGuestPair],
  )

  const fetchLeaderboard = useCallback(async () => {
    setLeaderboardLoading(true)
    try {
      const res = await fetch('/api/leaderboard', { credentials: 'include' })
      if (!res.ok) return
      const data = await res.json()
      setLeaderboard(Array.isArray(data) ? data : [])
    } catch {
      // Non-fatal for the rank tab; leave as-is.
    } finally {
      setLeaderboardLoading(false)
    }
  }, [])

  const fetchRecommendations = useCallback(async () => {
    setRecommendationsLoading(true)
    try {
      const res = await fetch('/api/recommendations', {
        credentials: 'include',
      })
      if (!res.ok) return
      const data = await res.json()
      // Backend now returns { state, movies } so the UI can show the
      // right onboarding message for cold_start / awaiting_embeddings.
      const list = Array.isArray(data)
        ? data
        : Array.isArray(data.movies)
        ? data.movies
        : data.items || []
      setRecommendations(list)
    } catch {
      // Backend not reachable; silent fallback leaves list as-is.
    } finally {
      setRecommendationsLoading(false)
    }
  }, [])

  useEffect(() => {
    // Restore session from the httpOnly cookie if one is still valid.
    // 401 (no/expired cookie) just drops through to the landing view.
    fetch('/api/auth/me', { credentials: 'include' })
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => {
        if (data && data.id) {
          setUser(data)
          setView('dashboard')
        }
      })
      .catch(() => {})
  }, [])

  useEffect(() => {
    if (view !== 'dashboard' || !user) return

    if (dashTab === 'catalogue') {
      fetchMovies({
        targetPage: page,
        search: debouncedSearch,
        genre: selectedGenre,
        status: watchFilter,
      })
    } else if (dashTab === 'rank') {
      fetchMatchup()
      fetchLeaderboard()
    } else if (dashTab === 'recommendations') {
      fetchRecommendations()
    }
  }, [
    view,
    user,
    dashTab,
    page,
    debouncedSearch,
    selectedGenre,
    watchFilter,
    fetchMovies,
    fetchMatchup,
    fetchLeaderboard,
    fetchRecommendations,
  ])

  const handleAuthSubmit = async (e) => {
    e.preventDefault()
    setError('')

    if (view === 'signup' && password !== confirmPassword) {
      setError('Passwords do not match.')
      return
    }

    setLoading(true)
    const endpoint = view === 'signup' ? '/api/auth/signup' : '/api/auth/login'

    // Backend uses an httpOnly session cookie (see ADR-008), so there is
    // no token to stash in localStorage. `credentials: 'include'` makes
    // fetch send/accept cookies even when the API is on a different port
    // in dev (Vite proxies /api/* to :8000; same-origin in prod).
    const body = view === 'signup'
      ? { email, user_name: userName, password }
      : { email, password }

    try {
      const res = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        credentials: 'include',
        body: JSON.stringify(body),
      })
      const data = await res.json()

      if (!res.ok) {
        // FastAPI validation errors are arrays; surface the first readable one.
        const detail = Array.isArray(data.detail)
          ? data.detail[0]?.msg || 'Authentication failed.'
          : data.detail || 'Authentication failed.'
        throw new Error(detail)
      }

      // Success: the cookie is already set on the response. `data` is the
      // UserOut shape ({id, email, user_name}).
      setUser(data)
      setPage(1)
      setDashTab('catalogue')
      setView('dashboard')
      // Clear the signup-only field so toggling back to login doesn't carry it.
      setUserName('')
      setConfirmPassword('')
      // Guest state is now either migrated or intentionally discarded.
      // (Migration itself is deferred to a future PR — see ADR-008.)
      clearGuestState()
      setGuestState(loadGuestState())
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  const handleToggleWatched = async (movie) => {
    const nextWatched = !movie.is_watched
    setTogglingMovieId(movie.id)

    // Optimistic update so the button state flips immediately.
    setMovies((prev) =>
      prev.map((m) => (m.id === movie.id ? { ...m, is_watched: nextWatched } : m))
    )
    setWatchedCount((c) => (nextWatched ? c + 1 : Math.max(0, c - 1)))

    try {
      const res = await fetch(`/api/catalogue/${movie.id}`, {
        method: nextWatched ? 'POST' : 'DELETE',
        credentials: 'include',
      })
      if (res.ok) {
        const data = await res.json()
        if (typeof data.watched_count === 'number') {
          setWatchedCount(data.watched_count)
        }
      } else {
        // Roll back the optimistic flip on failure so the UI is honest.
        setMovies((prev) =>
          prev.map((m) =>
            m.id === movie.id ? { ...m, is_watched: !nextWatched } : m,
          ),
        )
        setWatchedCount((c) =>
          nextWatched ? Math.max(0, c - 1) : c + 1,
        )
      }
    } finally {
      setTogglingMovieId(null)
    }
  }

  const handleChooseWinner = useCallback(
    async (winner) => {
      if (submittingChoice || !matchup) return

      setSubmittingChoice(true)
      try {
        // Backend expects {movie_a_id, movie_b_id, outcome} where outcome
        // is 'a'|'b'|'draw' relative to the matchup's own A/B assignment.
        const outcome = winner.id === matchup.movie_a.id ? 'a' : 'b'
        const res = await fetch('/api/matchup/submit', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          credentials: 'include',
          body: JSON.stringify({
            movie_a_id: matchup.movie_a.id,
            movie_b_id: matchup.movie_b.id,
            outcome,
          }),
        })
        if (res.ok) {
          const data = await res.json()
          // Capture the delta so the cards can flash winner/loser with the
          // rating change — same shape as guestDelta so the JSX can mirror
          // the guest layout.
          const winnerSide = outcome === 'a' ? data.movie_a : data.movie_b
          const loserSide = outcome === 'a' ? data.movie_b : data.movie_a
          setRankDelta({
            winner: {
              movieId: winnerSide.movie_id,
              ratingBefore: winnerSide.before.rating,
              ratingAfter: winnerSide.after.rating,
            },
            loser: {
              movieId: loserSide.movie_id,
              ratingBefore: loserSide.before.rating,
              ratingAfter: loserSide.after.rating,
            },
          })
          window.setTimeout(() => setRankDelta(null), 900)
          // Refresh leaderboard so the ratings flow into the Favourites
          // panel. Fire-and-forget; no await.
          fetchLeaderboard()
          // Fetch next pair.
          await fetchMatchup()
        }
      } finally {
        setSubmittingChoice(false)
      }
    },
    [submittingChoice, matchup, fetchMatchup, fetchLeaderboard],
  )

  useEffect(() => {
    if (view !== 'dashboard' || dashTab !== 'rank' || !matchup || submittingChoice) {
      return
    }
    const onKeyDown = (e) => {
      if (e.target.tagName === 'INPUT' || e.target.tagName === 'TEXTAREA') return
      if (e.key === '1' || e.key === 'ArrowLeft') {
        handleChooseWinner(matchup.movie_a, matchup.movie_b)
      } else if (e.key === '2' || e.key === 'ArrowRight') {
        handleChooseWinner(matchup.movie_b, matchup.movie_a)
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [view, dashTab, matchup, submittingChoice, handleChooseWinner])

  const handleLogout = () => {
    // Fire-and-forget: revokes the session row and clears the cookie.
    fetch('/api/auth/logout', {
      method: 'POST',
      credentials: 'include',
    }).catch(() => {})
    setUser(null)
    setEmail('')
    setUserName('')
    setPassword('')
    setConfirmPassword('')
    setSearchInput('')
    setSelectedGenre('all')
    setWatchFilter('all')
    setPage(1)
    setMatchup(null)
    setRecommendations([])
    setView('landing')
  }

  return (
    <div className="min-h-screen bg-[#08080A] text-[#F3F1EC] flex flex-col relative">
      <div className="pointer-events-none fixed inset-0 prism-glow" />

      {/* Top Navigation */}
      <header className="relative z-20 border-b border-white/[0.08] bg-[#08080A]/80 backdrop-blur-md sticky top-0">
        <div className="max-w-5xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between">
          <button
            onClick={() => setView(user ? 'dashboard' : 'landing')}
            className="flex items-center gap-2.5 group"
          >
            <EclipseMark className="w-6 h-6" />
            <span className="font-semibold tracking-[0.24em] text-sm sm:text-base text-[#F3F1EC]">
              STARK
            </span>
          </button>

          <nav className="flex items-center gap-2 sm:gap-3">
            {user ? (
              <button
                onClick={handleLogout}
                className="px-3.5 py-1.5 rounded-full text-xs font-medium border border-white/15 text-[#F3F1EC] hover:bg-white/[0.06] transition"
              >
                Log out
              </button>
            ) : (
              <>
                <button
                  onClick={() => {
                    setError('')
                    setView('login')
                  }}
                  className="px-3.5 py-1.5 rounded-full text-xs sm:text-sm font-medium text-[#B8B3AA] hover:text-[#F3F1EC] transition"
                >
                  Log in
                </button>
                <button
                  onClick={() => {
                    setError('')
                    setView('signup')
                  }}
                  className="px-4 py-1.5 rounded-full text-xs sm:text-sm font-medium bg-[#F3F1EC] text-[#08080A] hover:bg-white transition"
                >
                  Sign up
                </button>
              </>
            )}
          </nav>
        </div>
      </header>

      <main className="relative z-10 flex-1">
        {view === 'landing' && (
          <div className="max-w-xl mx-auto px-4 sm:px-6 pt-24 pb-24 text-center relative">
            <OrbitBackdrop />

            <div className="relative z-10">
              <EclipseMark className="w-10 h-10 mx-auto mb-8" />
              <h1 className="font-fairytale-display fairytale-title text-5xl sm:text-7xl text-[#F3F1EC]">
                STARK
              </h1>
              <p className="font-fairytale-body fairytale-tagline text-2xl sm:text-3xl text-[#B8B3AA] mt-6">
                What&rsquo;s your favourite{' '}
                <span className="line-through text-[#6E6A63] decoration-[#F43F5E] decoration-2">
                  scary
                </span>{' '}
                movie?
              </p>
            </div>

            <div className="relative z-10 flex flex-col sm:flex-row items-center justify-center gap-3 pt-10">
              <button
                onClick={() => {
                  setError('')
                  setGuestDelta(null)
                  if (guestPool.length === 0) {
                    loadGuestPool()
                  } else if (!guestMatchup) {
                    setGuestMatchup(pickPairFromPool(guestPool, null))
                  }
                  setView('guest')
                }}
                className="w-full sm:w-auto px-7 py-3 rounded-full text-sm font-medium bg-[#F3F1EC] text-[#08080A] hover:bg-white transition"
              >
                Try it
              </button>
              <button
                onClick={() => {
                  setError('')
                  setView('signup')
                }}
                className="w-full sm:w-auto px-7 py-3 rounded-full text-sm font-medium border border-white/15 bg-[#111115]/80 text-[#F3F1EC] hover:border-white/35 transition"
              >
                Create account
              </button>
              <button
                onClick={() => {
                  setError('')
                  setView('login')
                }}
                className="w-full sm:w-auto px-7 py-3 rounded-full text-sm font-medium text-[#B8B3AA] hover:text-[#F3F1EC] transition"
              >
                Sign in
              </button>
            </div>
          </div>
        )}

        {/* Guest ranking (no auth) */}
        {view === 'guest' && (
          <div className="max-w-5xl mx-auto px-4 sm:px-6 py-10 sm:py-14">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="font-fairytale-display fairytale-title text-3xl sm:text-4xl text-[#F3F1EC]">
                  PICK ONE
                </h2>
                <p className="text-sm text-[#9A958C] mt-1">
                  {guestState.matches.length} pick{guestState.matches.length === 1 ? '' : 's'} so far — nothing is saved to an account.
                </p>
              </div>
              <button
                onClick={() => setView('landing')}
                className="px-3.5 py-1.5 rounded-full text-xs border border-white/15 text-[#B8B3AA] hover:text-[#F3F1EC] transition"
              >
                Back
              </button>
            </div>

            {guestMatchLoading && !guestMatchup ? (
              <div className="mt-10 rounded-2xl bg-[#111115]/90 border border-white/[0.08] p-14 text-center text-xs text-[#9A958C]">
                Loading...
              </div>
            ) : guestMatchup ? (
              <div className="mt-8 grid grid-cols-1 md:grid-cols-2 gap-6">
                {[
                  { movie: guestMatchup.movie_a, opponent: guestMatchup.movie_b },
                  { movie: guestMatchup.movie_b, opponent: guestMatchup.movie_a },
                ].map(({ movie, opponent }) => {
                  const isWinnerFlash =
                    guestDelta?.winner.movieId === movie.id
                  const isLoserFlash =
                    guestDelta?.loser.movieId === movie.id
                  const flashDelta = isWinnerFlash
                    ? guestDelta.winner.ratingAfter -
                      guestDelta.winner.ratingBefore
                    : isLoserFlash
                    ? guestDelta.loser.ratingAfter -
                      guestDelta.loser.ratingBefore
                    : null
                  return (
                    <button
                      key={movie.id}
                      type="button"
                      disabled={guestMatchLoading}
                      onClick={() => handleGuestPick(movie, opponent)}
                      className={`relative text-left rounded-2xl bg-[#111115]/95 border p-6 sm:p-8 flex flex-col justify-between focus:outline-none disabled:opacity-50 min-h-[260px] transition ${
                        isWinnerFlash
                          ? 'border-emerald-300/70 shadow-[0_0_40px_-10px_rgba(110,231,183,0.5)]'
                          : isLoserFlash
                          ? 'border-rose-400/60 opacity-70'
                          : 'border-white/[0.1] hover:border-white/40'
                      }`}
                    >
                      {flashDelta != null && (
                        <span
                          className={`absolute top-4 right-4 font-mono-code text-sm px-2 py-1 rounded-md ${
                            isWinnerFlash
                              ? 'bg-emerald-300/15 text-emerald-200'
                              : 'bg-rose-400/15 text-rose-200'
                          }`}
                        >
                          {flashDelta >= 0 ? '+' : ''}
                          {flashDelta.toFixed(1)}
                        </span>
                      )}
                      <div>
                        {movie.poster_path && (
                          <img
                            src={`https://image.tmdb.org/t/p/w500${movie.poster_path}`}
                            alt=""
                            className="w-full aspect-[2/3] object-cover rounded-lg mb-4 border border-white/[0.06]"
                            loading="lazy"
                          />
                        )}
                        <div className="text-xs text-[#7E7970] mb-3">
                          {movie.release_year ?? '—'}
                        </div>

                        <h3 className="font-serif-display text-3xl sm:text-4xl text-[#F3F1EC] leading-tight">
                          {movie.title}
                        </h3>

                        {Array.isArray(movie.genres) && movie.genres.length > 0 && (
                          <div className="flex flex-wrap gap-1.5 mt-3">
                            {movie.genres.map((g) => (
                              <span
                                key={g}
                                className="text-[10px] px-2 py-0.5 rounded bg-white/[0.05] text-[#A6A198]"
                              >
                                {g}
                              </span>
                            ))}
                          </div>
                        )}

                        <p className="text-sm text-[#9A958C] mt-3 line-clamp-4 leading-relaxed">
                          {movie.overview}
                        </p>
                      </div>
                    </button>
                  )
                })}
              </div>
            ) : (
              <div className="mt-10 rounded-2xl bg-[#111115]/90 border border-white/[0.08] p-10 text-center text-sm text-[#9A958C]">
                Couldn&rsquo;t load a pair. Make sure the backend is running.
              </div>
            )}

            <div className="mt-5 flex justify-end">
              <button
                type="button"
                disabled={guestMatchLoading || guestPool.length < 2}
                onClick={nextGuestPair}
                className="px-4 py-2 rounded-full text-xs border border-white/12 text-[#9A958C] hover:text-[#F3F1EC] hover:border-white/30 transition"
              >
                Skip
              </button>
            </div>

            {/* Guest leaderboard */}
            {guestState.matches.length > 0 && (
              <div className="mt-12 pt-8 border-t border-white/[0.08]">
                <h3 className="font-fairytale-display text-2xl sm:text-3xl text-[#F3F1EC] tracking-[0.18em]">
                  YOUR FAVOURITES
                </h3>
                <div className="mt-5 space-y-2">
                  {guestLeaderboard(guestState).slice(0, 10).map((row, idx) => {
                    const isExpanded = expandedRow === row.id
                    // Normalise RD to a 0-1 "confidence" where 350 (fresh) = 0
                    // and ~50 (well-calibrated) = 1. Clamp into [0, 1].
                    const confidence = Math.max(
                      0,
                      Math.min(1, (350 - row.rd) / 300),
                    )
                    const isTop = idx === 0
                    return (
                      <div
                        key={row.id}
                        className={`rounded-lg bg-[#111115]/80 border transition ${
                          isTop
                            ? 'border-[#F3F1EC]/40 shadow-[0_0_30px_-12px_rgba(243,241,236,0.3)]'
                            : 'border-white/[0.07]'
                        }`}
                      >
                        <button
                          type="button"
                          onClick={() =>
                            setExpandedRow(isExpanded ? null : row.id)
                          }
                          className="w-full px-4 py-3 flex items-center gap-3 text-left hover:bg-white/[0.02] rounded-lg transition"
                        >
                          <span className="text-sm text-[#7E7970] w-6 shrink-0">
                            {String(idx + 1).padStart(2, '0')}
                          </span>
                          <span
                            className={`font-serif-display truncate flex-1 ${
                              isTop
                                ? 'text-2xl text-[#F3F1EC]'
                                : 'text-lg text-[#F3F1EC]'
                            }`}
                          >
                            {row.title}
                          </span>
                          <div className="flex items-center gap-3 shrink-0">
                            <div className="flex flex-col items-end">
                              <span
                                className={`font-mono-code ${
                                  isTop ? 'text-base text-[#F3F1EC]' : 'text-sm text-[#C5C0B7]'
                                }`}
                              >
                                {Math.round(row.rating)}
                              </span>
                              <span className="text-[10px] text-[#6E6A63]">
                                ±{Math.round(row.rd)}
                              </span>
                            </div>
                            <div
                              className="h-6 w-1 rounded-full bg-white/[0.08] overflow-hidden"
                              title={`Rating confidence: ${Math.round(confidence * 100)}%`}
                            >
                              <div
                                className="w-full bg-[#F3F1EC]/60 origin-bottom"
                                style={{
                                  height: `${Math.round(confidence * 100)}%`,
                                  marginTop: `${Math.round((1 - confidence) * 100)}%`,
                                }}
                              />
                            </div>
                            <span className="text-[11px] text-[#7E7970] w-12 text-right">
                              {row.wins}W–{row.losses}L
                            </span>
                          </div>
                        </button>

                        {isExpanded && (
                          <div className="px-4 pb-4 pt-1 border-t border-white/[0.06] grid grid-cols-[auto_1fr] gap-4">
                            {row.poster_path && (
                              <img
                                src={`https://image.tmdb.org/t/p/w342${row.poster_path}`}
                                alt=""
                                className="w-24 rounded-md border border-white/[0.06]"
                                loading="lazy"
                              />
                            )}
                            <div className="min-w-0">
                              <div className="text-xs text-[#7E7970]">
                                {row.release_year ?? '—'}
                                {Array.isArray(row.genres) && row.genres.length > 0
                                  ? ` · ${row.genres.join(', ')}`
                                  : ''}
                              </div>
                              <div className="mt-2 flex flex-wrap gap-x-5 gap-y-1 font-mono-code text-[11px] text-[#9A958C]">
                                <span>
                                  rating <span className="text-[#F3F1EC]">{row.rating.toFixed(1)}</span>
                                </span>
                                <span>
                                  deviation <span className="text-[#F3F1EC]">±{row.rd.toFixed(1)}</span>
                                </span>
                                <span>
                                  score <span className="text-[#F3F1EC]">{row.score.toFixed(1)}</span>
                                </span>
                              </div>
                              <p className="mt-2 text-xs text-[#9A958C] leading-relaxed line-clamp-4">
                                {row.overview || ''}
                              </p>
                            </div>
                          </div>
                        )}
                      </div>
                    )
                  })}
                </div>

                <div className="mt-6 flex flex-wrap items-center justify-between gap-3">
                  <button
                    type="button"
                    onClick={() => {
                      clearGuestState()
                      setGuestState(loadGuestState())
                      setGuestDelta(null)
                    }}
                    className="px-3.5 py-1.5 rounded-full text-xs border border-white/12 text-[#9A958C] hover:text-rose-300 hover:border-rose-400/40 transition"
                  >
                    Clear my list
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setError('')
                      setMigratePrompt(true)
                      setView('signup')
                    }}
                    className="px-5 py-2 rounded-full text-sm bg-[#F3F1EC] text-[#08080A] font-medium hover:bg-white transition"
                  >
                    Save my list — create account
                  </button>
                </div>
              </div>
            )}
          </div>
        )}

        {/* Login & Signup */}
        {(view === 'login' || view === 'signup') && (
          <div className="max-w-md mx-auto px-4 py-14 sm:py-24">
            <div className="rounded-2xl bg-[#111115]/95 border border-white/[0.1] p-7 sm:p-9 shadow-2xl backdrop-blur-sm">
              <div className="flex flex-col items-center text-center">
                <EclipseMark className="w-8 h-8 mb-4" />
                <h2 className="font-serif-display text-3xl text-[#F3F1EC]">
                  {view === 'signup' ? 'Create account' : 'Sign in'}
                </h2>
              </div>

              {view === 'signup' && guestState.matches.length > 0 && (
                <div className="mt-5 p-3 rounded-lg bg-[#F3F1EC]/[0.04] border border-white/10 text-xs text-[#B8B3AA] flex items-start gap-3">
                  <input
                    id="migrate-guest"
                    type="checkbox"
                    checked={migratePrompt}
                    onChange={(e) => setMigratePrompt(e.target.checked)}
                    className="mt-0.5"
                  />
                  <label htmlFor="migrate-guest" className="leading-relaxed cursor-pointer">
                    Import my {guestState.matches.length} pick
                    {guestState.matches.length === 1 ? '' : 's'} into my new
                    account. Unchecking this will discard my guest list.
                  </label>
                </div>
              )}

              {error && (
                <div className="mt-5 p-3 rounded-lg bg-rose-500/10 border border-rose-500/30 text-rose-200 text-xs leading-relaxed">
                  {error}
                </div>
              )}

              <form onSubmit={handleAuthSubmit} className="mt-6 space-y-4">
                <div>
                  <label className="block text-xs text-[#9A958C] mb-1.5">
                    Email
                  </label>
                  <input
                    type="email"
                    required
                    autoComplete="email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    className="w-full px-3.5 py-2.5 rounded-lg bg-[#08080A] border border-white/12 text-sm text-[#F3F1EC] placeholder-[#57534E] focus:outline-none focus:border-white/40 transition"
                  />
                </div>

                {view === 'signup' && (
                  <div>
                    <label className="block text-xs text-[#9A958C] mb-1.5">
                      Username
                    </label>
                    <input
                      type="text"
                      required
                      minLength={3}
                      maxLength={30}
                      pattern="[A-Za-z0-9_-]{3,30}"
                      title="3–30 characters: letters, digits, _ or -"
                      autoComplete="username"
                      value={userName}
                      onChange={(e) => setUserName(e.target.value)}
                      className="w-full px-3.5 py-2.5 rounded-lg bg-[#08080A] border border-white/12 text-sm text-[#F3F1EC] placeholder-[#57534E] focus:outline-none focus:border-white/40 transition"
                    />
                  </div>
                )}

                <div>
                  <label className="block text-xs text-[#9A958C] mb-1.5">
                    Password
                  </label>
                  <input
                    type="password"
                    required
                    minLength={8}
                    autoComplete={view === 'signup' ? 'new-password' : 'current-password'}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    className="w-full px-3.5 py-2.5 rounded-lg bg-[#08080A] border border-white/12 text-sm text-[#F3F1EC] placeholder-[#57534E] focus:outline-none focus:border-white/40 transition"
                  />
                </div>

                {view === 'signup' && (
                  <div>
                    <label className="block text-xs text-[#9A958C] mb-1.5">
                      Confirm password
                    </label>
                    <input
                      type="password"
                      required
                      minLength={8}
                      autoComplete="new-password"
                      value={confirmPassword}
                      onChange={(e) => setConfirmPassword(e.target.value)}
                      className="w-full px-3.5 py-2.5 rounded-lg bg-[#08080A] border border-white/12 text-sm text-[#F3F1EC] placeholder-[#57534E] focus:outline-none focus:border-white/40 transition"
                    />
                  </div>
                )}

                <button
                  type="submit"
                  disabled={loading}
                  className="w-full mt-2 py-2.5 rounded-full text-sm font-medium bg-[#F3F1EC] text-[#08080A] hover:bg-white disabled:opacity-50 transition"
                >
                  {loading ? 'Please wait...' : view === 'signup' ? 'Sign up' : 'Log in'}
                </button>
              </form>

              <p className="mt-6 text-center text-xs text-[#9A958C]">
                {view === 'signup' ? 'Already have an account? ' : "Don't have an account? "}
                <button
                  type="button"
                  onClick={() => {
                    setError('')
                    setView(view === 'signup' ? 'login' : 'signup')
                  }}
                  className="text-[#F3F1EC] underline underline-offset-4 hover:text-white font-medium"
                >
                  {view === 'signup' ? 'Log in' : 'Sign up'}
                </button>
              </p>
            </div>
          </div>
        )}

        {/* Dashboard */}
        {view === 'dashboard' && user && (
          <div className="max-w-5xl mx-auto px-4 sm:px-6 py-8 sm:py-12">
            {/* Tabs */}
            <div className="flex items-center gap-1 bg-[#111115] p-1 rounded-full border border-white/[0.08] w-fit mx-auto">
              {[
                { id: 'catalogue', label: 'Catalogue' },
                { id: 'rank', label: 'Rank' },
                { id: 'recommendations', label: 'Recommendations' },
              ].map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setDashTab(tab.id)}
                  className={`px-4 sm:px-5 py-1.5 rounded-full text-xs sm:text-sm transition ${
                    dashTab === tab.id
                      ? 'bg-[#F3F1EC] text-[#08080A] font-medium'
                      : 'text-[#9A958C] hover:text-[#F3F1EC]'
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            {/* CATALOGUE */}
            {dashTab === 'catalogue' && (
              <>
                <div className="mt-8 flex flex-col sm:flex-row gap-3 justify-between">
                  <input
                    type="search"
                    value={searchInput}
                    onChange={(e) => setSearchInput(e.target.value)}
                    placeholder="Search films..."
                    className="w-full sm:w-80 px-3.5 py-2 rounded-lg bg-[#111115] border border-white/10 text-sm text-[#F3F1EC] placeholder-[#57534E] focus:outline-none focus:border-white/35 transition"
                  />

                  <div className="flex items-center gap-1.5 bg-[#111115] p-1 rounded-lg border border-white/[0.08] self-start">
                    {[
                      { id: 'all', label: 'All' },
                      { id: 'watched', label: 'Watched' },
                      { id: 'unwatched', label: 'Unwatched' },
                    ].map((tab) => (
                      <button
                        key={tab.id}
                        type="button"
                        onClick={() => {
                          setWatchFilter(tab.id)
                          setPage(1)
                        }}
                        className={`px-3 py-1 rounded-md text-xs transition ${
                          watchFilter === tab.id
                            ? 'bg-[#F3F1EC] text-[#08080A] font-medium'
                            : 'text-[#9A958C] hover:text-[#F3F1EC]'
                        }`}
                      >
                        {tab.label}
                      </button>
                    ))}
                  </div>
                </div>

                {genres.length > 0 && (
                  <div className="mt-4 flex items-center gap-1.5 overflow-x-auto pb-2">
                    <button
                      type="button"
                      onClick={() => {
                        setSelectedGenre('all')
                        setPage(1)
                      }}
                      className={`shrink-0 px-3 py-1 rounded-full text-xs border transition ${
                        selectedGenre === 'all'
                          ? 'bg-white/[0.14] text-[#F3F1EC] border-white/30'
                          : 'bg-[#111115]/70 text-[#8E8980] border-white/[0.07] hover:text-[#F3F1EC]'
                      }`}
                    >
                      All
                    </button>
                    {genres.map((g) => {
                      const genreKey = g.id ?? g.name ?? g
                      const genreLabel = g.name ?? g
                      const isActive = String(selectedGenre) === String(genreKey)

                      return (
                        <button
                          key={genreKey}
                          type="button"
                          onClick={() => {
                            setSelectedGenre(genreKey)
                            setPage(1)
                          }}
                          className={`shrink-0 px-3 py-1 rounded-full text-xs border transition ${
                            isActive
                              ? 'bg-white/[0.14] text-[#F3F1EC] border-white/30'
                              : 'bg-[#111115]/70 text-[#8E8980] border-white/[0.07] hover:text-[#F3F1EC]'
                          }`}
                        >
                          {genreLabel}
                        </button>
                      )
                    })}
                  </div>
                )}

                <div className="mt-6 grid grid-cols-1 md:grid-cols-2 gap-5">
                  {catalogLoading ? (
                    <div className="col-span-full rounded-xl bg-[#111115]/90 border border-white/[0.08] p-12 text-center text-xs text-[#9A958C]">
                      Loading...
                    </div>
                  ) : movies.length > 0 ? (
                    movies.map((movie, idx) => (
                      <article
                        key={movie.id || idx}
                        className={`rounded-xl bg-[#111115]/90 border p-5 sm:p-6 flex flex-col justify-between ${
                          movie.is_watched ? 'border-white/25' : 'border-white/[0.08]'
                        }`}
                      >
                        <div>
                          <div className="text-xs text-[#7E7970] mb-2">
                            {movie.release_year || movie.year || '—'}
                          </div>

                          <h3 className="font-serif-display text-2xl sm:text-3xl text-[#F3F1EC] leading-snug">
                            {movie.title}
                          </h3>

                          {Array.isArray(movie.genres) && movie.genres.length > 0 && (
                            <div className="flex flex-wrap gap-1.5 mt-2">
                              {movie.genres.map((g) => (
                                <span
                                  key={g}
                                  className="text-[10px] px-2 py-0.5 rounded bg-white/[0.05] text-[#A6A198]"
                                >
                                  {g}
                                </span>
                              ))}
                            </div>
                          )}

                          <p className="text-sm text-[#9A958C] mt-2.5 line-clamp-3 leading-relaxed">
                            {movie.overview || movie.description}
                          </p>
                        </div>

                        <div className="pt-4 mt-4 border-t border-white/[0.07]">
                          <button
                            type="button"
                            disabled={togglingMovieId === movie.id}
                            onClick={() => handleToggleWatched(movie)}
                            className={`w-full py-2 px-4 rounded-lg text-xs border transition ${
                              movie.is_watched
                                ? 'bg-[#F3F1EC] text-[#08080A] border-[#F3F1EC] font-medium hover:bg-white'
                                : 'bg-[#08080A]/80 text-[#F3F1EC] border-white/15 hover:border-white/40'
                            } disabled:opacity-40`}
                          >
                            {movie.is_watched ? 'Watched' : 'Add to catalogue'}
                          </button>
                        </div>
                      </article>
                    ))
                  ) : (
                    <div className="col-span-full rounded-xl bg-[#111115]/90 border border-white/[0.08] p-10 text-center text-sm text-[#9A958C]">
                      No films match.
                    </div>
                  )}
                </div>

                {totalPages > 1 && (
                  <div className="mt-10 pt-6 border-t border-white/[0.08] flex items-center justify-between gap-4">
                    <button
                      type="button"
                      disabled={page <= 1 || catalogLoading}
                      onClick={() => {
                        setPage((p) => Math.max(1, p - 1))
                        window.scrollTo({ top: 0, behavior: 'smooth' })
                      }}
                      className="px-4 py-2 rounded-full text-xs border border-white/15 text-[#F3F1EC] hover:bg-white/[0.06] disabled:opacity-35 transition"
                    >
                      Previous
                    </button>

                    <span className="text-xs text-[#9A958C]">
                      {page} / {totalPages}
                    </span>

                    <button
                      type="button"
                      disabled={page >= totalPages || catalogLoading}
                      onClick={() => {
                        setPage((p) => Math.min(totalPages, p + 1))
                        window.scrollTo({ top: 0, behavior: 'smooth' })
                      }}
                      className="px-4 py-2 rounded-full text-xs border border-white/15 text-[#F3F1EC] hover:bg-white/[0.06] disabled:opacity-35 transition"
                    >
                      Next
                    </button>
                  </div>
                )}
              </>
            )}

            {/* RANK */}
            {dashTab === 'rank' && (
              <div className="mt-10">
                {matchLoading && !matchup ? (
                  <div className="rounded-2xl bg-[#111115]/90 border border-white/[0.08] p-14 text-center text-xs text-[#9A958C]">
                    Loading...
                  </div>
                ) : matchup ? (
                  <div>
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                      {[matchup.movie_a, matchup.movie_b].map((movie) => {
                        const isWinnerFlash =
                          rankDelta?.winner.movieId === movie.id
                        const isLoserFlash =
                          rankDelta?.loser.movieId === movie.id
                        const flashDelta = isWinnerFlash
                          ? rankDelta.winner.ratingAfter -
                            rankDelta.winner.ratingBefore
                          : isLoserFlash
                          ? rankDelta.loser.ratingAfter -
                            rankDelta.loser.ratingBefore
                          : null
                        return (
                          <button
                            key={movie.id}
                            type="button"
                            disabled={submittingChoice}
                            onClick={() => handleChooseWinner(movie)}
                            className={`relative text-left rounded-2xl bg-[#111115]/95 border p-6 sm:p-8 flex flex-col justify-between focus:outline-none disabled:opacity-50 min-h-[260px] transition ${
                              isWinnerFlash
                                ? 'border-emerald-300/70 shadow-[0_0_40px_-10px_rgba(110,231,183,0.5)]'
                                : isLoserFlash
                                ? 'border-rose-400/60 opacity-70'
                                : 'border-white/[0.1] hover:border-white/40'
                            }`}
                          >
                            {flashDelta != null && (
                              <span
                                className={`absolute top-4 right-4 font-mono-code text-sm px-2 py-1 rounded-md ${
                                  isWinnerFlash
                                    ? 'bg-emerald-300/15 text-emerald-200'
                                    : 'bg-rose-400/15 text-rose-200'
                                }`}
                              >
                                {flashDelta >= 0 ? '+' : ''}
                                {flashDelta.toFixed(1)}
                              </span>
                            )}
                            <div>
                              {movie.poster_path && (
                                <img
                                  src={`https://image.tmdb.org/t/p/w500${movie.poster_path}`}
                                  alt=""
                                  className="w-full aspect-[2/3] object-cover rounded-lg mb-4 border border-white/[0.06]"
                                  loading="lazy"
                                />
                              )}
                              <div className="text-xs text-[#7E7970] mb-3">
                                {movie.release_year ?? '—'}
                              </div>

                              <h3 className="font-serif-display text-3xl sm:text-4xl text-[#F3F1EC] leading-tight">
                                {movie.title}
                              </h3>

                              {Array.isArray(movie.genres) && movie.genres.length > 0 && (
                                <div className="flex flex-wrap gap-1.5 mt-3">
                                  {movie.genres.map((g) => (
                                    <span
                                      key={g}
                                      className="text-[10px] px-2 py-0.5 rounded bg-white/[0.05] text-[#A6A198]"
                                    >
                                      {g}
                                    </span>
                                  ))}
                                </div>
                              )}

                              <p className="text-sm text-[#9A958C] mt-3 line-clamp-4 leading-relaxed">
                                {movie.overview}
                              </p>
                            </div>
                          </button>
                        )
                      })}
                    </div>

                    <div className="mt-5 flex justify-end">
                      <button
                        type="button"
                        disabled={matchLoading || submittingChoice}
                        onClick={fetchMatchup}
                        className="px-4 py-2 rounded-full text-xs border border-white/12 text-[#9A958C] hover:text-[#F3F1EC] hover:border-white/30 transition"
                      >
                        Skip
                      </button>
                    </div>

                    {/* Favourites (signed-in leaderboard) */}
                    {leaderboard.length > 0 && (
                      <div className="mt-12 pt-8 border-t border-white/[0.08]">
                        <h3 className="font-fairytale-display text-2xl sm:text-3xl text-[#F3F1EC] tracking-[0.18em]">
                          YOUR FAVOURITES
                        </h3>
                        <div className="mt-5 space-y-2">
                          {leaderboard.slice(0, 10).map((row, idx) => {
                            const isExpanded = expandedRow === row.id
                            const confidence = Math.max(
                              0,
                              Math.min(1, (350 - row.rd) / 300),
                            )
                            const isTop = idx === 0
                            return (
                              <div
                                key={row.id}
                                className={`rounded-lg bg-[#111115]/80 border transition ${
                                  isTop
                                    ? 'border-[#F3F1EC]/40 shadow-[0_0_30px_-12px_rgba(243,241,236,0.3)]'
                                    : 'border-white/[0.07]'
                                }`}
                              >
                                <button
                                  type="button"
                                  onClick={() =>
                                    setExpandedRow(isExpanded ? null : row.id)
                                  }
                                  className="w-full px-4 py-3 flex items-center gap-3 text-left hover:bg-white/[0.02] rounded-lg transition"
                                >
                                  <span className="text-sm text-[#7E7970] w-6 shrink-0">
                                    {String(idx + 1).padStart(2, '0')}
                                  </span>
                                  <span
                                    className={`font-serif-display truncate flex-1 ${
                                      isTop
                                        ? 'text-2xl text-[#F3F1EC]'
                                        : 'text-lg text-[#F3F1EC]'
                                    }`}
                                  >
                                    {row.title}
                                  </span>
                                  <div className="flex items-center gap-3 shrink-0">
                                    <div className="flex flex-col items-end">
                                      <span
                                        className={`font-mono-code ${
                                          isTop ? 'text-base text-[#F3F1EC]' : 'text-sm text-[#C5C0B7]'
                                        }`}
                                      >
                                        {Math.round(row.rating)}
                                      </span>
                                      <span className="text-[10px] text-[#6E6A63]">
                                        ±{Math.round(row.rd)}
                                      </span>
                                    </div>
                                    <div
                                      className="h-6 w-1 rounded-full bg-white/[0.08] overflow-hidden"
                                      title={`Rating confidence: ${Math.round(confidence * 100)}%`}
                                    >
                                      <div
                                        className="w-full bg-[#F3F1EC]/60 origin-bottom"
                                        style={{
                                          height: `${Math.round(confidence * 100)}%`,
                                          marginTop: `${Math.round((1 - confidence) * 100)}%`,
                                        }}
                                      />
                                    </div>
                                    <span className="text-[11px] text-[#7E7970] w-12 text-right">
                                      {row.wins}W–{row.losses}L
                                    </span>
                                  </div>
                                </button>

                                {isExpanded && (
                                  <div className="px-4 pb-4 pt-1 border-t border-white/[0.06] grid grid-cols-[auto_1fr] gap-4">
                                    {row.poster_path && (
                                      <img
                                        src={`https://image.tmdb.org/t/p/w342${row.poster_path}`}
                                        alt=""
                                        className="w-24 rounded-md border border-white/[0.06]"
                                        loading="lazy"
                                      />
                                    )}
                                    <div className="min-w-0">
                                      <div className="text-xs text-[#7E7970]">
                                        {row.release_year ?? '—'}
                                        {Array.isArray(row.genres) && row.genres.length > 0
                                          ? ` · ${row.genres.join(', ')}`
                                          : ''}
                                      </div>
                                      <div className="mt-2 flex flex-wrap gap-x-5 gap-y-1 font-mono-code text-[11px] text-[#9A958C]">
                                        <span>
                                          rating <span className="text-[#F3F1EC]">{row.rating.toFixed(1)}</span>
                                        </span>
                                        <span>
                                          deviation <span className="text-[#F3F1EC]">±{row.rd.toFixed(1)}</span>
                                        </span>
                                        <span>
                                          score <span className="text-[#F3F1EC]">{row.conservative_score.toFixed(1)}</span>
                                        </span>
                                      </div>
                                      <p className="mt-2 text-xs text-[#9A958C] leading-relaxed line-clamp-4">
                                        {row.overview || ''}
                                      </p>
                                    </div>
                                  </div>
                                )}
                              </div>
                            )
                          })}
                        </div>
                      </div>
                    )}
                    {leaderboardLoading && leaderboard.length === 0 && (
                      <div className="mt-8 text-center text-xs text-[#7E7970]">
                        Loading favourites…
                      </div>
                    )}
                  </div>
                ) : (
                  <div>
                    <div className="rounded-2xl bg-[#111115]/90 border border-white/[0.08] p-10 sm:p-14 text-center max-w-lg mx-auto">
                      <p className="text-sm text-[#9A958C]">
                        {rankEmptyReason ||
                          'Add at least two films to your catalogue to start ranking.'}
                      </p>
                      {leaderboard.length < 2 && (
                        <button
                          type="button"
                          onClick={() => setDashTab('catalogue')}
                          className="mt-6 px-6 py-2.5 rounded-full text-xs bg-[#F3F1EC] text-[#08080A] font-medium hover:bg-white transition"
                        >
                          Go to catalogue
                        </button>
                      )}
                    </div>

                    {/* Still show the leaderboard when we're on cooldown
                        so the user has something to look at while they
                        wait for pairs to free up. */}
                    {leaderboard.length > 0 && (
                      <div className="mt-12 pt-8 border-t border-white/[0.08]">
                        <h3 className="font-fairytale-display text-2xl sm:text-3xl text-[#F3F1EC] tracking-[0.18em]">
                          YOUR FAVOURITES
                        </h3>
                        <div className="mt-5 space-y-2">
                          {leaderboard.slice(0, 10).map((row, idx) => {
                            const isExpanded = expandedRow === row.id
                            const confidence = Math.max(
                              0,
                              Math.min(1, (350 - row.rd) / 300),
                            )
                            const isTop = idx === 0
                            return (
                              <div
                                key={row.id}
                                className={`rounded-lg bg-[#111115]/80 border transition ${
                                  isTop
                                    ? 'border-[#F3F1EC]/40 shadow-[0_0_30px_-12px_rgba(243,241,236,0.3)]'
                                    : 'border-white/[0.07]'
                                }`}
                              >
                                <button
                                  type="button"
                                  onClick={() =>
                                    setExpandedRow(isExpanded ? null : row.id)
                                  }
                                  className="w-full px-4 py-3 flex items-center gap-3 text-left hover:bg-white/[0.02] rounded-lg transition"
                                >
                                  <span className="text-sm text-[#7E7970] w-6 shrink-0">
                                    {String(idx + 1).padStart(2, '0')}
                                  </span>
                                  <span
                                    className={`font-serif-display truncate flex-1 ${
                                      isTop
                                        ? 'text-2xl text-[#F3F1EC]'
                                        : 'text-lg text-[#F3F1EC]'
                                    }`}
                                  >
                                    {row.title}
                                  </span>
                                  <div className="flex items-center gap-3 shrink-0">
                                    <div className="flex flex-col items-end">
                                      <span
                                        className={`font-mono-code ${
                                          isTop ? 'text-base text-[#F3F1EC]' : 'text-sm text-[#C5C0B7]'
                                        }`}
                                      >
                                        {Math.round(row.rating)}
                                      </span>
                                      <span className="text-[10px] text-[#6E6A63]">
                                        ±{Math.round(row.rd)}
                                      </span>
                                    </div>
                                    <div
                                      className="h-6 w-1 rounded-full bg-white/[0.08] overflow-hidden"
                                      title={`Rating confidence: ${Math.round(confidence * 100)}%`}
                                    >
                                      <div
                                        className="w-full bg-[#F3F1EC]/60 origin-bottom"
                                        style={{
                                          height: `${Math.round(confidence * 100)}%`,
                                          marginTop: `${Math.round((1 - confidence) * 100)}%`,
                                        }}
                                      />
                                    </div>
                                    <span className="text-[11px] text-[#7E7970] w-12 text-right">
                                      {row.wins}W–{row.losses}L
                                    </span>
                                  </div>
                                </button>

                                {isExpanded && (
                                  <div className="px-4 pb-4 pt-1 border-t border-white/[0.06] grid grid-cols-[auto_1fr] gap-4">
                                    {row.poster_path && (
                                      <img
                                        src={`https://image.tmdb.org/t/p/w342${row.poster_path}`}
                                        alt=""
                                        className="w-24 rounded-md border border-white/[0.06]"
                                        loading="lazy"
                                      />
                                    )}
                                    <div className="min-w-0">
                                      <div className="text-xs text-[#7E7970]">
                                        {row.release_year ?? '—'}
                                        {Array.isArray(row.genres) && row.genres.length > 0
                                          ? ` · ${row.genres.join(', ')}`
                                          : ''}
                                      </div>
                                      <div className="mt-2 flex flex-wrap gap-x-5 gap-y-1 font-mono-code text-[11px] text-[#9A958C]">
                                        <span>
                                          rating <span className="text-[#F3F1EC]">{row.rating.toFixed(1)}</span>
                                        </span>
                                        <span>
                                          deviation <span className="text-[#F3F1EC]">±{row.rd.toFixed(1)}</span>
                                        </span>
                                        <span>
                                          score <span className="text-[#F3F1EC]">{row.conservative_score.toFixed(1)}</span>
                                        </span>
                                      </div>
                                      <p className="mt-2 text-xs text-[#9A958C] leading-relaxed line-clamp-4">
                                        {row.overview || ''}
                                      </p>
                                    </div>
                                  </div>
                                )}
                              </div>
                            )
                          })}
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}

            {/* RECOMMENDATIONS */}
            {dashTab === 'recommendations' && (
              <div className="mt-10">
                {recommendationsLoading ? (
                  <div className="rounded-xl bg-[#111115]/90 border border-white/[0.08] p-12 text-center text-xs text-[#9A958C]">
                    Loading...
                  </div>
                ) : recommendations.length > 0 ? (
                  <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
                    {recommendations.map((movie, idx) => (
                      <article
                        key={movie.id || idx}
                        className="rounded-xl bg-[#111115]/90 border border-white/[0.08] p-5 sm:p-6"
                      >
                        <div className="text-xs text-[#7E7970] mb-2">
                          {movie.release_year || movie.year || '—'}
                        </div>
                        <h3 className="font-serif-display text-2xl sm:text-3xl text-[#F3F1EC] leading-snug">
                          {movie.title}
                        </h3>
                        {Array.isArray(movie.genres) && movie.genres.length > 0 && (
                          <div className="flex flex-wrap gap-1.5 mt-2">
                            {movie.genres.map((g) => (
                              <span
                                key={g}
                                className="text-[10px] px-2 py-0.5 rounded bg-white/[0.05] text-[#A6A198]"
                              >
                                {g}
                              </span>
                            ))}
                          </div>
                        )}
                        <p className="text-sm text-[#9A958C] mt-2.5 line-clamp-3 leading-relaxed">
                          {movie.overview || movie.description}
                        </p>
                      </article>
                    ))}
                  </div>
                ) : (
                  <div className="rounded-2xl bg-[#111115]/90 border border-white/[0.08] p-10 text-center max-w-lg mx-auto">
                    <p className="text-sm text-[#9A958C]">
                      Rank a few films to get recommendations.
                    </p>
                    <button
                      type="button"
                      onClick={() => setDashTab('rank')}
                      className="mt-6 px-6 py-2.5 rounded-full text-xs bg-[#F3F1EC] text-[#08080A] font-medium hover:bg-white transition"
                    >
                      Go to rank
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </main>

      <footer className="relative z-10 border-t border-white/[0.06] py-6 text-center text-[11px] text-[#6E6A63]">
        STARK
      </footer>
    </div>
  )
}
