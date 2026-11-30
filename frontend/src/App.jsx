import { useState, useEffect, useCallback } from 'react'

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

function HeroOrbitBackdrop() {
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
  const [dashTab, setDashTab] = useState('archive') // 'archive' | 'compare' | 'rankings'
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [confirmPassword, setConfirmPassword] = useState('')
  const [user, setUser] = useState(null)

  // Global archive & pagination state
  const [movies, setMovies] = useState([])
  const [genres, setGenres] = useState([])
  const [page, setPage] = useState(1)
  const [totalPages, setTotalPages] = useState(1)
  const [totalMovies, setTotalMovies] = useState(0)
  const [watchedCount, setWatchedCount] = useState(0)
  const [catalogLoading, setCatalogLoading] = useState(false)

  // Archive filter controls
  const [searchInput, setSearchInput] = useState('')
  const [debouncedSearch, setDebouncedSearch] = useState('')
  const [selectedGenre, setSelectedGenre] = useState('all')
  const [watchFilter, setWatchFilter] = useState('all') // 'all' | 'watched' | 'unwatched'
  const [togglingMovieId, setTogglingMovieId] = useState(null)

  // Pairwise Elo Arena state
  const [matchup, setMatchup] = useState(null) // { movie_a, movie_b }
  const [matchLoading, setMatchLoading] = useState(false)
  const [submittingChoice, setSubmittingChoice] = useState(false)
  const [lastResult, setLastResult] = useState(null) // { winnerTitle, winnerDelta, loserTitle, loserDelta }

  // Personal Elo Leaderboard state
  const [rankings, setRankings] = useState([])
  const [rankingsLoading, setRankingsLoading] = useState(false)

  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  // Debounce search input
  useEffect(() => {
    const timer = setTimeout(() => {
      setDebouncedSearch(searchInput.trim())
      setPage(1)
    }, 300)
    return () => clearTimeout(timer)
  }, [searchInput])

  // Fetch available genres from Neon
  useEffect(() => {
    fetch('/api/genres')
      .then((res) => (res.ok ? res.json() : []))
      .then((data) => setGenres(Array.isArray(data) ? data : data.genres || []))
      .catch(() => {})
  }, [])

  // Fetch a single page of the global archive
  const fetchMovies = useCallback(
    async ({
      targetPage = 1,
      search = '',
      genre = 'all',
      status = 'all',
      tokenOverride = null,
      isPreview = false,
    } = {}) => {
      const token = tokenOverride ?? localStorage.getItem('token')
      const headers = token ? { Authorization: `Bearer ${token}` } : {}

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
        const res = await fetch(`/api/movies?${params.toString()}`, { headers })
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

  // Fetch next head-to-head pair from user's watched catalogue
  const fetchMatchup = useCallback(async (excludePair = null) => {
    const token = localStorage.getItem('token')
    if (!token) return

    setMatchLoading(true)
    try {
      const params = new URLSearchParams()
      if (excludePair) {
        params.set('exclude_a', String(excludePair.a))
        params.set('exclude_b', String(excludePair.b))
      }
      const query = params.toString() ? `?${params.toString()}` : ''
      const res = await fetch(`/api/matchup${query}`, {
        headers: { Authorization: `Bearer ${token}` },
      })
      if (!res.ok) {
        setMatchup(null)
        return
      }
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

  // Fetch user's personal Elo-ranked catalogue
  const fetchRankings = useCallback(async () => {
    const token = localStorage.getItem('token')
    if (!token) return

    setRankingsLoading(true)
    try {
      const res = await fetch('/api/catalogue', {
        headers: { Authorization: `Bearer ${token}` },
      })
      if (!res.ok) return
      const data = await res.json()
      const list = Array.isArray(data) ? data : data.items || []
      setRankings(list)
      setWatchedCount(list.length)
    } catch {
      // Backend not connected yet
    } finally {
      setRankingsLoading(false)
    }
  }, [])

  // Restore session on mount
  useEffect(() => {
    const savedToken = localStorage.getItem('token')
    const savedEmail = localStorage.getItem('user_email')
    if (savedToken && savedEmail) {
      setUser({ email: savedEmail })
      setView('dashboard')
    } else {
      fetchMovies({ isPreview: true })
    }
  }, [fetchMovies])

  // Load data for active dashboard tab
  useEffect(() => {
    if (view !== 'dashboard' || !user) return

    if (dashTab === 'archive') {
      fetchMovies({
        targetPage: page,
        search: debouncedSearch,
        genre: selectedGenre,
        status: watchFilter,
      })
    } else if (dashTab === 'compare') {
      fetchMatchup()
    } else if (dashTab === 'rankings') {
      fetchRankings()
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
    fetchRankings,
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

    try {
      const res = await fetch(endpoint, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ email, password }),
      })
      const data = await res.json()

      if (!res.ok) {
        throw new Error(data.detail || 'Authentication failed.')
      }

      if (data.access_token) {
        localStorage.setItem('token', data.access_token)
        localStorage.setItem('user_email', email)
        setUser({ email })
        setPage(1)
        setDashTab('archive')
        setView('dashboard')
      } else {
        setView('login')
        setError('Account created. Sign in to continue.')
      }
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  // Add or remove movie from user's watched catalogue
  const handleToggleWatched = async (movie) => {
    const token = localStorage.getItem('token')
    if (!token) return

    const nextWatched = !movie.is_watched
    setTogglingMovieId(movie.id)

    // Optimistic update
    setMovies((prev) =>
      prev.map((m) =>
        m.id === movie.id
          ? { ...m, is_watched: nextWatched, elo: nextWatched ? m.elo ?? 1200 : null }
          : m
      )
    )
    setWatchedCount((c) => (nextWatched ? c + 1 : Math.max(0, c - 1)))

    try {
      const res = await fetch(`/api/catalogue/${movie.id}`, {
        method: nextWatched ? 'POST' : 'DELETE',
        headers: { Authorization: `Bearer ${token}` },
      })
      if (res.ok) {
        const data = await res.json()
        if (typeof data.watched_count === 'number') {
          setWatchedCount(data.watched_count)
        }
      }
    } finally {
      setTogglingMovieId(null)
    }
  }

  // Record 1v1 preference and update Elo ratings
  const handleChooseWinner = useCallback(
    async (winner, loser) => {
      const token = localStorage.getItem('token')
      if (!token || submittingChoice) return

      setSubmittingChoice(true)
      try {
        const res = await fetch('/api/matchup', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({
            winner_id: winner.id,
            loser_id: loser.id,
          }),
        })

        if (res.ok) {
          const data = await res.json()
          setLastResult({
            winnerTitle: winner.title,
            winnerDelta: data.winner_delta ?? 16,
            winnerElo: data.winner_elo,
            loserTitle: loser.title,
            loserDelta: data.loser_delta ?? -16,
          })

          if (data.next_matchup?.movie_a && data.next_matchup?.movie_b) {
            setMatchup(data.next_matchup)
          } else {
            await fetchMatchup({ a: winner.id, b: loser.id })
          }
        }
      } finally {
        setSubmittingChoice(false)
      }
    },
    [submittingChoice, fetchMatchup]
  )

  // Keyboard shortcuts (1 / 2 or Left / Right arrow) in Compare Arena
  useEffect(() => {
    if (view !== 'dashboard' || dashTab !== 'compare' || !matchup || submittingChoice) {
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
    localStorage.removeItem('token')
    localStorage.removeItem('user_email')
    setUser(null)
    setEmail('')
    setPassword('')
    setConfirmPassword('')
    setSearchInput('')
    setSelectedGenre('all')
    setWatchFilter('all')
    setPage(1)
    setMatchup(null)
    setLastResult(null)
    setView('landing')
    fetchMovies({ isPreview: true })
  }

  const formattedTotal = totalMovies > 0 ? totalMovies.toLocaleString() : '2,000+'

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
            <EclipseMark className="w-6 h-6 transition-transform duration-500 group-hover:rotate-90" />
            <span className="font-semibold tracking-[0.24em] text-sm sm:text-base text-[#F3F1EC]">
              STARK
            </span>
          </button>

          <nav className="flex items-center gap-2 sm:gap-3">
            {user ? (
              <>
                <span className="hidden sm:inline font-mono-code text-xs text-[#9A958C] mr-2">
                  {user.email}
                </span>
                <button
                  onClick={handleLogout}
                  className="px-3.5 py-1.5 rounded-full text-xs font-medium border border-white/15 text-[#F3F1EC] hover:bg-white/[0.06] transition"
                >
                  Log Out
                </button>
              </>
            ) : (
              <>
                <button
                  onClick={() => {
                    setError('')
                    setView('login')
                  }}
                  className="px-3.5 py-1.5 rounded-full text-xs sm:text-sm font-medium text-[#B8B3AA] hover:text-[#F3F1EC] transition"
                >
                  Log In
                </button>
                <button
                  onClick={() => {
                    setError('')
                    setView('signup')
                  }}
                  className="px-4 py-1.5 rounded-full text-xs sm:text-sm font-medium bg-[#F3F1EC] text-[#08080A] hover:bg-white transition"
                >
                  Sign Up
                </button>
              </>
            )}
          </nav>
        </div>
      </header>

      {/* Main Content */}
      <main className="relative z-10 flex-1">
        {view === 'landing' && (
          <div className="max-w-5xl mx-auto px-4 sm:px-6 pt-16 pb-24 sm:pt-24 sm:pb-32 relative">
            <HeroOrbitBackdrop />

            <section className="relative z-10 text-center max-w-2xl mx-auto space-y-6">
              <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full border border-white/10 bg-white/[0.03]">
                <span className="w-1.5 h-1.5 rounded-full bg-[#F3F1EC]" />
                <span className="font-mono-code text-[11px] uppercase tracking-[0.2em] text-[#A6A198]">
                  {formattedTotal} Films • Pairwise Elo Ranking
                </span>
              </div>

              <h1 className="font-serif-display text-5xl sm:text-7xl font-normal tracking-tight leading-[1.03] text-[#F3F1EC]">
                Out of endless noise,{' '}
                <span className="italic text-[#D6D1C7]">
                  keep the stories
                </span>{' '}
                that stay with you.
              </h1>

              <p className="text-base sm:text-lg text-[#9A958C] max-w-xl mx-auto leading-relaxed">
                Build your personal watched catalogue, compare two films at a time, and let an Elo ladder reveal what you truly love most.
              </p>

              <div className="flex flex-col sm:flex-row items-center justify-center gap-3 pt-3">
                <button
                  onClick={() => {
                    setError('')
                    setView('signup')
                  }}
                  className="w-full sm:w-auto px-7 py-3 rounded-full text-sm font-medium bg-[#F3F1EC] text-[#08080A] hover:bg-white transition shadow-[0_0_30px_rgba(243,241,236,0.15)]"
                >
                  Create Account
                </button>
                <button
                  onClick={() => {
                    setError('')
                    setView('login')
                  }}
                  className="w-full sm:w-auto px-7 py-3 rounded-full text-sm font-medium border border-white/15 bg-[#111115]/80 text-[#F3F1EC] hover:border-white/35 transition"
                >
                  Sign In
                </button>
              </div>
            </section>

            {/* How It Works & Preview */}
            <section className="relative z-10 mt-24 sm:mt-32">
              <div className="flex items-center justify-between border-b border-white/[0.08] pb-4 mb-8">
                <span className="font-mono-code text-xs uppercase tracking-[0.2em] text-[#9A958C]">
                  Index // How Rankings Emerge
                </span>
                <span className="font-mono-code text-xs text-[#6E6A63]">
                  0001 — {totalMovies > 0 ? String(totalMovies).padStart(4, '0') : '2000+'}
                </span>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-5">
                {[
                  {
                    code: '01 / CATALOGUE',
                    title: 'Mark What You Watched',
                    body: 'Select the films you have actually seen from an expanding archive of thousands of releases.',
                  },
                  {
                    code: '02 / HEAD-TO-HEAD',
                    title: 'Choose Between Two',
                    body: 'No arbitrary 1–10 guesswork. Simply pick which of two watched films you prefer.',
                  },
                  {
                    code: '03 / PERSONAL ELO',
                    title: 'Watch Your Ladder Form',
                    body: 'Every matchup updates each film’s Elo rating, converging on a true ranked list of your favorites.',
                  },
                ].map((item) => (
                  <div
                    key={item.code}
                    className="rounded-xl bg-[#111115]/90 border border-white/[0.08] p-6 prism-card"
                  >
                    <span className="font-mono-code text-[11px] tracking-[0.18em] text-[#7E7970]">
                      {item.code}
                    </span>
                    <h3 className="font-serif-display text-2xl text-[#F3F1EC] mt-3">
                      {item.title}
                    </h3>
                    <p className="text-sm text-[#9A958C] mt-2 leading-relaxed">
                      {item.body}
                    </p>
                  </div>
                ))}
              </div>
            </section>
          </div>
        )}

        {/* Login & Signup Card */}
        {(view === 'login' || view === 'signup') && (
          <div className="max-w-md mx-auto px-4 py-14 sm:py-24">
            <div className="rounded-2xl bg-[#111115]/95 border border-white/[0.1] p-7 sm:p-9 shadow-2xl backdrop-blur-sm">
              <div className="flex flex-col items-center text-center">
                <EclipseMark className="w-8 h-8 mb-4" />
                <h2 className="font-serif-display text-3xl sm:text-4xl text-[#F3F1EC]">
                  {view === 'signup' ? 'Create an Account' : 'Welcome Back'}
                </h2>
                <p className="text-sm text-[#9A958C] mt-1.5">
                  {view === 'signup'
                    ? 'Enter your email and a password to start building your catalogue.'
                    : 'Sign in with your email and password.'}
                </p>
              </div>

              {error && (
                <div className="mt-5 p-3 rounded-lg bg-rose-500/10 border border-rose-500/30 text-rose-200 text-xs leading-relaxed">
                  {error}
                </div>
              )}

              <form onSubmit={handleAuthSubmit} className="mt-6 space-y-4">
                <div>
                  <label className="block font-mono-code text-[11px] uppercase tracking-[0.16em] text-[#9A958C] mb-1.5">
                    Email
                  </label>
                  <input
                    type="email"
                    required
                    autoComplete="email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    placeholder="you@example.com"
                    className="w-full px-3.5 py-2.5 rounded-lg bg-[#08080A] border border-white/12 text-sm text-[#F3F1EC] placeholder-[#57534E] focus:outline-none focus:border-white/40 transition"
                  />
                </div>

                <div>
                  <label className="block font-mono-code text-[11px] uppercase tracking-[0.16em] text-[#9A958C] mb-1.5">
                    Password
                  </label>
                  <input
                    type="password"
                    required
                    minLength={8}
                    autoComplete={view === 'signup' ? 'new-password' : 'current-password'}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder="At least 8 characters"
                    className="w-full px-3.5 py-2.5 rounded-lg bg-[#08080A] border border-white/12 text-sm text-[#F3F1EC] placeholder-[#57534E] focus:outline-none focus:border-white/40 transition"
                  />
                </div>

                {view === 'signup' && (
                  <div>
                    <label className="block font-mono-code text-[11px] uppercase tracking-[0.16em] text-[#9A958C] mb-1.5">
                      Confirm Password
                    </label>
                    <input
                      type="password"
                      required
                      minLength={8}
                      autoComplete="new-password"
                      value={confirmPassword}
                      onChange={(e) => setConfirmPassword(e.target.value)}
                      placeholder="Re-enter password"
                      className="w-full px-3.5 py-2.5 rounded-lg bg-[#08080A] border border-white/12 text-sm text-[#F3F1EC] placeholder-[#57534E] focus:outline-none focus:border-white/40 transition"
                    />
                  </div>
                )}

                <button
                  type="submit"
                  disabled={loading}
                  className="w-full mt-2 py-2.5 rounded-full text-sm font-medium bg-[#F3F1EC] text-[#08080A] hover:bg-white disabled:opacity-50 transition"
                >
                  {loading
                    ? 'Please wait...'
                    : view === 'signup'
                    ? 'Sign Up'
                    : 'Log In'}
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
                  {view === 'signup' ? 'Log In' : 'Sign Up'}
                </button>
              </p>
            </div>
          </div>
        )}

        {/* Authenticated Workspace */}
        {view === 'dashboard' && user && (
          <div className="max-w-5xl mx-auto px-4 sm:px-6 py-8 sm:py-12">
            {/* Workspace Header & Navigation Tabs */}
            <div className="border-b border-white/[0.08] pb-6 flex flex-col md:flex-row md:items-end justify-between gap-5">
              <div>
                <span className="font-mono-code text-[11px] uppercase tracking-[0.2em] text-[#9A958C]">
                  Personal Catalogue // {watchedCount} Watched
                </span>
                <h2 className="font-serif-display text-3xl sm:text-5xl text-[#F3F1EC] mt-1">
                  {dashTab === 'archive' && 'Select Watched Films'}
                  {dashTab === 'compare' && 'Head-to-Head'}
                  {dashTab === 'rankings' && 'Your Elo Ladder'}
                </h2>
              </div>

              {/* 3-Mode Switcher */}
              <div className="flex items-center gap-1 bg-[#111115] p-1 rounded-full border border-white/[0.08] self-start md:self-auto">
                {[
                  { id: 'archive', label: '01 Archive' },
                  { id: 'compare', label: '02 Compare' },
                  { id: 'rankings', label: '03 Rankings' },
                ].map((tab) => (
                  <button
                    key={tab.id}
                    type="button"
                    onClick={() => setDashTab(tab.id)}
                    className={`px-3.5 sm:px-4 py-1.5 rounded-full font-mono-code text-xs transition ${
                      dashTab === tab.id
                        ? 'bg-[#F3F1EC] text-[#08080A] font-medium'
                        : 'text-[#9A958C] hover:text-[#F3F1EC]'
                    }`}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>
            </div>

            {/* TAB 1: GLOBAL ARCHIVE (BUILD WATCHED CATALOGUE) */}
            {dashTab === 'archive' && (
              <>
                <div className="mt-6 flex flex-col sm:flex-row gap-3 justify-between">
                  <input
                    type="search"
                    value={searchInput}
                    onChange={(e) => setSearchInput(e.target.value)}
                    placeholder={`Search across ${formattedTotal} films...`}
                    className="w-full sm:w-80 px-3.5 py-2 rounded-lg bg-[#111115] border border-white/10 text-sm text-[#F3F1EC] placeholder-[#57534E] focus:outline-none focus:border-white/35 transition"
                  />

                  <div className="flex items-center gap-1.5 bg-[#111115] p-1 rounded-lg border border-white/[0.08] self-start">
                    {[
                      { id: 'all', label: 'All' },
                      { id: 'watched', label: 'In Catalogue' },
                      { id: 'unwatched', label: 'Unwatched' },
                    ].map((tab) => (
                      <button
                        key={tab.id}
                        type="button"
                        onClick={() => {
                          setWatchFilter(tab.id)
                          setPage(1)
                        }}
                        className={`px-3 py-1 rounded-md font-mono-code text-xs transition ${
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

                {/* Genre Filter Pills */}
                {genres.length > 0 && (
                  <div className="mt-4 flex items-center gap-1.5 overflow-x-auto pb-2">
                    <button
                      type="button"
                      onClick={() => {
                        setSelectedGenre('all')
                        setPage(1)
                      }}
                      className={`shrink-0 px-3 py-1 rounded-full font-mono-code text-[11px] border transition ${
                        selectedGenre === 'all'
                          ? 'bg-white/[0.14] text-[#F3F1EC] border-white/30'
                          : 'bg-[#111115]/70 text-[#8E8980] border-white/[0.07] hover:text-[#F3F1EC]'
                      }`}
                    >
                      All Genres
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
                          className={`shrink-0 px-3 py-1 rounded-full font-mono-code text-[11px] border transition ${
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

                {/* Paginated Movie Cards */}
                <div className="mt-6 grid grid-cols-1 md:grid-cols-2 gap-5">
                  {catalogLoading ? (
                    <div className="col-span-full rounded-xl bg-[#111115]/90 border border-white/[0.08] p-12 text-center">
                      <p className="font-mono-code text-xs uppercase tracking-[0.2em] text-[#9A958C]">
                        Loading Page {page}...
                      </p>
                    </div>
                  ) : movies.length > 0 ? (
                    movies.map((movie, idx) => {
                      const globalIndex = (page - 1) * PAGE_SIZE + idx + 1
                      return (
                        <article
                          key={movie.id || idx}
                          className={`rounded-xl bg-[#111115]/90 border p-5 sm:p-6 flex flex-col justify-between prism-card ${
                            movie.is_watched
                              ? 'border-white/25'
                              : 'border-white/[0.08]'
                          }`}
                        >
                          <div>
                            <div className="flex items-center justify-between font-mono-code text-[11px] text-[#7E7970] mb-2.5">
                              <span>
                                NO. {String(globalIndex).padStart(4, '0')} •{' '}
                                {movie.release_year || movie.year || '—'}
                              </span>
                              {movie.is_watched && movie.elo != null && (
                                <span className="text-[#F3F1EC]">
                                  {Math.round(movie.elo)} ELO
                                </span>
                              )}
                            </div>

                            <h3 className="font-serif-display text-2xl sm:text-3xl text-[#F3F1EC] leading-snug">
                              {movie.title}
                            </h3>

                            {Array.isArray(movie.genres) && movie.genres.length > 0 && (
                              <div className="flex flex-wrap gap-1.5 mt-2">
                                {movie.genres.map((g) => (
                                  <span
                                    key={g}
                                    className="font-mono-code text-[10px] uppercase tracking-wider px-2 py-0.5 rounded bg-white/[0.05] text-[#A6A198]"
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

                          <div className="pt-4 mt-4 border-t border-white/[0.07] flex items-center justify-between">
                            <button
                              type="button"
                              disabled={togglingMovieId === movie.id}
                              onClick={() => handleToggleWatched(movie)}
                              className={`w-full py-2 px-4 rounded-lg font-mono-code text-xs uppercase tracking-[0.14em] border transition ${
                                movie.is_watched
                                  ? 'bg-[#F3F1EC] text-[#08080A] border-[#F3F1EC] font-medium hover:bg-white'
                                  : 'bg-[#08080A]/80 text-[#F3F1EC] border-white/15 hover:border-white/40'
                              } disabled:opacity-40`}
                            >
                              {movie.is_watched ? '✓ In Watched Catalogue' : '+ Mark Watched'}
                            </button>
                          </div>
                        </article>
                      )
                    })
                  ) : (
                    <div className="col-span-full rounded-xl bg-[#111115]/90 border border-white/[0.08] p-10 text-center">
                      <p className="font-serif-display text-2xl text-[#F3F1EC]">
                        {totalMovies === 0 && !debouncedSearch && selectedGenre === 'all' && watchFilter === 'all'
                          ? 'Connect /api/movies in api.py to load your Neon catalog.'
                          : 'No films match your current search or filter.'}
                      </p>
                    </div>
                  )}
                </div>

                {/* Pagination Footer */}
                {totalPages > 1 && (
                  <div className="mt-10 pt-6 border-t border-white/[0.08] flex items-center justify-between gap-4">
                    <button
                      type="button"
                      disabled={page <= 1 || catalogLoading}
                      onClick={() => {
                        setPage((p) => Math.max(1, p - 1))
                        window.scrollTo({ top: 0, behavior: 'smooth' })
                      }}
                      className="px-4 py-2 rounded-full font-mono-code text-xs border border-white/15 text-[#F3F1EC] hover:bg-white/[0.06] disabled:opacity-35 transition"
                    >
                      &larr; Previous
                    </button>

                    <span className="font-mono-code text-xs text-[#9A958C]">
                      PAGE <span className="text-[#F3F1EC]">{page}</span> OF{' '}
                      <span className="text-[#F3F1EC]">{totalPages}</span>
                    </span>

                    <button
                      type="button"
                      disabled={page >= totalPages || catalogLoading}
                      onClick={() => {
                        setPage((p) => Math.min(totalPages, p + 1))
                        window.scrollTo({ top: 0, behavior: 'smooth' })
                      }}
                      className="px-4 py-2 rounded-full font-mono-code text-xs border border-white/15 text-[#F3F1EC] hover:bg-white/[0.06] disabled:opacity-35 transition"
                    >
                      Next &rarr;
                    </button>
                  </div>
                )}
              </>
            )}

            {/* TAB 2: 1V1 PAIRWISE ELO ARENA */}
            {dashTab === 'compare' && (
              <div className="mt-8">
                {/* Recent Elo Shift Banner */}
                {lastResult && (
                  <div className="mb-6 px-4 py-3 rounded-xl bg-[#111115] border border-white/10 flex flex-wrap items-center justify-between gap-2 font-mono-code text-xs">
                    <span className="text-[#9A958C]">
                      LAST MATCH //{' '}
                      <span className="text-[#F3F1EC]">{lastResult.winnerTitle}</span>{' '}
                      <span className="text-sky-300">
                        (+{Math.round(Math.abs(lastResult.winnerDelta))})
                      </span>{' '}
                      def. {lastResult.loserTitle}{' '}
                      <span className="text-rose-300">
                        (-{Math.round(Math.abs(lastResult.loserDelta))})
                      </span>
                    </span>
                    {lastResult.winnerElo != null && (
                      <span className="text-[#7E7970]">
                        NEW ELO: {Math.round(lastResult.winnerElo)}
                      </span>
                    )}
                  </div>
                )}

                {matchLoading && !matchup ? (
                  <div className="rounded-2xl bg-[#111115]/90 border border-white/[0.08] p-14 text-center">
                    <p className="font-mono-code text-xs uppercase tracking-[0.2em] text-[#9A958C]">
                      Pairing Contenders...
                    </p>
                  </div>
                ) : matchup ? (
                  <div>
                    <div className="text-center mb-6">
                      <p className="font-mono-code text-xs uppercase tracking-[0.2em] text-[#9A958C]">
                        Which film stayed with you more?
                      </p>
                    </div>

                    <div className="grid grid-cols-1 md:grid-cols-2 gap-6 relative">
                      {[
                        { movie: matchup.movie_a, opponent: matchup.movie_b, keyHint: '1' },
                        { movie: matchup.movie_b, opponent: matchup.movie_a, keyHint: '2' },
                      ].map(({ movie, opponent, keyHint }) => (
                        <button
                          key={movie.id}
                          type="button"
                          disabled={submittingChoice}
                          onClick={() => handleChooseWinner(movie, opponent)}
                          className="text-left rounded-2xl bg-[#111115]/95 border border-white/[0.1] p-6 sm:p-8 flex flex-col justify-between prism-card hover:border-white/40 focus:outline-none focus:border-white/50 disabled:opacity-50 group min-h-[260px]"
                        >
                          <div>
                            <div className="flex items-center justify-between font-mono-code text-[11px] text-[#7E7970] mb-4">
                              <span>
                                {movie.release_year || movie.year || '—'} •{' '}
                                {Math.round(movie.elo ?? 1200)} ELO
                              </span>
                              <span className="px-2 py-0.5 rounded border border-white/10 text-[#9A958C] group-hover:border-white/35 group-hover:text-[#F3F1EC] transition">
                                [{keyHint}]
                              </span>
                            </div>

                            <h3 className="font-serif-display text-3xl sm:text-4xl text-[#F3F1EC] leading-tight">
                              {movie.title}
                            </h3>

                            {Array.isArray(movie.genres) && movie.genres.length > 0 && (
                              <div className="flex flex-wrap gap-1.5 mt-3">
                                {movie.genres.map((g) => (
                                  <span
                                    key={g}
                                    className="font-mono-code text-[10px] uppercase tracking-wider px-2 py-0.5 rounded bg-white/[0.05] text-[#A6A198]"
                                  >
                                    {g}
                                  </span>
                                ))}
                              </div>
                            )}

                            <p className="text-sm text-[#9A958C] mt-3 line-clamp-4 leading-relaxed">
                              {movie.overview || movie.description}
                            </p>
                          </div>

                          <div className="pt-6 mt-6 border-t border-white/[0.07] flex items-center justify-between font-mono-code text-xs text-[#9A958C] group-hover:text-[#F3F1EC] transition">
                            <span>Select Favourite</span>
                            <span>&rarr;</span>
                          </div>
                        </button>
                      ))}
                    </div>

                    <div className="mt-6 flex items-center justify-between">
                      <span className="hidden sm:inline font-mono-code text-[11px] text-[#6E6A63]">
                        TIP // Press 1 or 2 on your keyboard
                      </span>
                      <button
                        type="button"
                        disabled={matchLoading || submittingChoice}
                        onClick={() =>
                          fetchMatchup({ a: matchup.movie_a.id, b: matchup.movie_b.id })
                        }
                        className="ml-auto px-4 py-2 rounded-full font-mono-code text-xs border border-white/12 text-[#9A958C] hover:text-[#F3F1EC] hover:border-white/30 transition"
                      >
                        Skip Pair
                      </button>
                    </div>
                  </div>
                ) : (
                  <div className="rounded-2xl bg-[#111115]/90 border border-white/[0.08] p-10 sm:p-14 text-center max-w-lg mx-auto">
                    <EclipseMark className="w-8 h-8 mx-auto mb-4" />
                    <h3 className="font-serif-display text-3xl text-[#F3F1EC]">
                      Add at least 2 watched films
                    </h3>
                    <p className="text-sm text-[#9A958C] mt-2 leading-relaxed">
                      You currently have {watchedCount} film{watchedCount === 1 ? '' : 's'} in your watched catalogue. Mark at least two films as watched to start comparing them head-to-head.
                    </p>
                    <button
                      type="button"
                      onClick={() => setDashTab('archive')}
                      className="mt-6 px-6 py-2.5 rounded-full text-xs font-mono-code uppercase tracking-[0.16em] bg-[#F3F1EC] text-[#08080A] font-medium hover:bg-white transition"
                    >
                      Browse Archive
                    </button>
                  </div>
                )}
              </div>
            )}

            {/* TAB 3: PERSONAL ELO LEADERBOARD */}
            {dashTab === 'rankings' && (
              <div className="mt-8">
                {rankingsLoading ? (
                  <div className="rounded-xl bg-[#111115]/90 border border-white/[0.08] p-12 text-center">
                    <p className="font-mono-code text-xs uppercase tracking-[0.2em] text-[#9A958C]">
                      Loading Your Ladder...
                    </p>
                  </div>
                ) : rankings.length > 0 ? (
                  <div className="space-y-3">
                    {rankings.map((movie, idx) => (
                      <div
                        key={movie.id || idx}
                        className="rounded-xl bg-[#111115]/90 border border-white/[0.08] px-5 py-4 flex items-center justify-between gap-4 prism-card"
                      >
                        <div className="flex items-center gap-4 min-w-0">
                          <span className="font-mono-code text-sm text-[#7E7970] w-8 shrink-0">
                            #{String(idx + 1).padStart(2, '0')}
                          </span>
                          <div className="min-w-0">
                            <h3 className="font-serif-display text-2xl text-[#F3F1EC] truncate">
                              {movie.title}
                            </h3>
                            <p className="font-mono-code text-[11px] text-[#7E7970]">
                              {movie.release_year || movie.year || '—'}
                              {Array.isArray(movie.genres) && movie.genres.length > 0
                                ? ` • ${movie.genres.join(' / ')}`
                                : ''}
                            </p>
                          </div>
                        </div>

                        <div className="text-right shrink-0 font-mono-code">
                          <div className="text-sm sm:text-base font-medium text-[#F3F1EC]">
                            {Math.round(movie.elo ?? 1200)} ELO
                          </div>
                          <div className="text-[11px] text-[#7E7970]">
                            {movie.wins ?? 0}W – {movie.losses ?? 0}L
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="rounded-2xl bg-[#111115]/90 border border-white/[0.08] p-10 text-center max-w-lg mx-auto">
                    <h3 className="font-serif-display text-3xl text-[#F3F1EC]">
                      Your catalogue is empty
                    </h3>
                    <p className="text-sm text-[#9A958C] mt-2">
                      Mark films as watched in the Archive, then compare them in Head-to-Head to build your personal Elo leaderboard.
                    </p>
                    <button
                      type="button"
                      onClick={() => setDashTab('archive')}
                      className="mt-6 px-6 py-2.5 rounded-full text-xs font-mono-code uppercase tracking-[0.16em] bg-[#F3F1EC] text-[#08080A] font-medium hover:bg-white transition"
                    >
                      Go to Archive
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>
        )}
      </main>

      {/* Footer */}
      <footer className="relative z-10 border-t border-white/[0.06] py-6 px-4 text-center font-mono-code text-[11px] uppercase tracking-[0.22em] text-[#6E6A63]">
        STARK
      </footer>
    </div>
  )
}