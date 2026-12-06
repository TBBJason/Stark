"""
Glicko-2 rating system (Glickman, 2013) in pure Python.

This is the canonical backend implementation. It MUST produce identical
results to `frontend/src/glicko2.js` to within the tolerance documented in
ADR-005 (rating ±0.01, volatility ±0.0001), so that:

  1. Guest picks can be replayed server-side at signup without the migrated
     leaderboard drifting from what the guest saw.
  2. The server-side matchup submit endpoint computes the same deltas the
     client's optimistic UI already displays.

Design rules kept from the JS version:
- Pure functions, no state, no DB access.
- Inputs are human-scale `{ rating, rd, volatility }` dicts; conversion to
  Glicko-2 internal (µ, φ) happens inside the module and is not exposed.
- The Illinois iteration tolerance is 1e-6 (Glickman's worked example uses
  the same).

If you touch this file, run `python -m unittest tests.test_glicko2` and
confirm the Glickman fixture still passes — that's the only thing standing
between the client and the server agreeing.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

# Conversion factor between human Glicko scale (mean 1500, initial RD 350)
# and Glicko-2 internal scale (mean 0, "small" φ). This is `173.7178` in
# every published reference — not a tunable.
GLICKO2_SCALE = 173.7178

DEFAULT_RATING = 1500.0
DEFAULT_RD = 350.0
DEFAULT_VOLATILITY = 0.06
DEFAULT_TAU = 0.5  # ADR-005: provisional until the R analysis pipeline tunes it.

# Illinois-method convergence tolerance for the volatility solve. Matches
# the JS reference and Glickman's worked example.
_CONVERGENCE_TOLERANCE = 1e-6


@dataclass(frozen=True)
class Rating:
    """
    A player's (or movie's) current Glicko-2 state on the human scale.

    Frozen so callers can't mutate by accident — every update returns a
    new Rating, matching the JS module's pure-function contract.
    """

    rating: float = DEFAULT_RATING
    rd: float = DEFAULT_RD
    volatility: float = DEFAULT_VOLATILITY


# Score from the player's perspective: 1 = won, 0 = lost, 0.5 = drew.
Score = Literal[0, 1] | float


@dataclass(frozen=True)
class MatchResult:
    """One opponent + the player's score against them, for a rating period."""

    opponent: Rating
    score: float


def new_rating() -> Rating:
    """A fresh Rating for a movie that has never been compared."""
    return Rating()


def _to_internal(r: Rating) -> tuple[float, float]:
    """Convert (rating, rd) to Glicko-2 internal (µ, φ)."""
    mu = (r.rating - DEFAULT_RATING) / GLICKO2_SCALE
    phi = r.rd / GLICKO2_SCALE
    return mu, phi


def _from_internal(mu: float, phi: float) -> tuple[float, float]:
    """Convert Glicko-2 internal (µ, φ) back to (rating, rd)."""
    rating = GLICKO2_SCALE * mu + DEFAULT_RATING
    rd = GLICKO2_SCALE * phi
    return rating, rd


def _g(phi: float) -> float:
    """g(φ) from Glickman 2013, step 3."""
    return 1.0 / math.sqrt(1.0 + (3.0 * phi * phi) / (math.pi * math.pi))


def _expected_score(mu: float, mu_j: float, phi_j: float) -> float:
    """E(µ, µⱼ, φⱼ) from Glickman 2013, step 3."""
    return 1.0 / (1.0 + math.exp(-_g(phi_j) * (mu - mu_j)))


def _update_volatility(
    sigma: float, phi: float, v: float, delta: float, tau: float
) -> float:
    """
    Solve for new volatility σ' using the Illinois algorithm.

    This is Glickman 2013, step 5. Illinois is a bracketing method like
    bisection but with a simple weight trick that typically converges in
    far fewer iterations; it's what the published algorithm specifies.
    """
    a = math.log(sigma * sigma)

    def f(x: float) -> float:
        ex = math.exp(x)
        num = ex * (delta * delta - phi * phi - v - ex)
        den = 2.0 * (phi * phi + v + ex) ** 2
        return num / den - (x - a) / (tau * tau)

    A = a
    if delta * delta > phi * phi + v:
        B = math.log(delta * delta - phi * phi - v)
    else:
        k = 1
        while f(a - k * tau) < 0:
            k += 1
        B = a - k * tau

    f_A = f(A)
    f_B = f(B)
    while abs(B - A) > _CONVERGENCE_TOLERANCE:
        C = A + (A - B) * f_A / (f_B - f_A)
        f_C = f(C)
        if f_C * f_B <= 0:
            A = B
            f_A = f_B
        else:
            f_A = f_A / 2.0
        B = C
        f_B = f_C

    return math.exp(A / 2.0)


def update_rating_period(
    player: Rating,
    results: list[MatchResult],
    tau: float = DEFAULT_TAU,
) -> Rating:
    """
    Apply a rating period of `results` to `player` and return the updated
    Rating. The input is not mutated (Rating is frozen).

    If `results` is empty, we still apply Glickman's step 6 — RD grows by
    sqrt(φ² + σ²) to reflect that the player sat out.
    """
    mu, phi = _to_internal(player)
    sigma = player.volatility

    if not results:
        new_phi = math.sqrt(phi * phi + sigma * sigma)
        rating, rd = _from_internal(mu, new_phi)
        return Rating(rating=rating, rd=rd, volatility=sigma)

    # Step 3: variance v.
    v_inverse = 0.0
    for res in results:
        mu_j, phi_j = _to_internal(res.opponent)
        g_j = _g(phi_j)
        e_j = _expected_score(mu, mu_j, phi_j)
        v_inverse += g_j * g_j * e_j * (1.0 - e_j)
    v = 1.0 / v_inverse

    # Step 4: Δ (rating improvement estimate before shrinkage).
    delta_sum = 0.0
    for res in results:
        mu_j, phi_j = _to_internal(res.opponent)
        delta_sum += _g(phi_j) * (res.score - _expected_score(mu, mu_j, phi_j))
    delta = v * delta_sum

    # Step 5: new σ via Illinois iteration.
    new_sigma = _update_volatility(sigma, phi, v, delta, tau)

    # Step 6: pre-period RD (φ*) grows with volatility.
    phi_star = math.sqrt(phi * phi + new_sigma * new_sigma)

    # Step 7: new φ' (evidence shrinks it) and µ'.
    new_phi = 1.0 / math.sqrt(1.0 / (phi_star * phi_star) + 1.0 / v)
    new_mu = mu + new_phi * new_phi * delta_sum

    rating, rd = _from_internal(new_mu, new_phi)
    return Rating(rating=rating, rd=rd, volatility=new_sigma)


def update_pair(
    player: Rating,
    opponent: Rating,
    score: float,
    tau: float = DEFAULT_TAU,
) -> tuple[Rating, Rating]:
    """
    One-head-to-head convenience wrapper. Returns `(new_player, new_opponent)`.

    `score` is from the player's perspective: 1 won, 0 lost, 0.5 draw.
    The opponent sees (1 - score). This is exactly what the matchup
    submit endpoint calls on every pick.

    Note: each side is updated against the OTHER'S pre-match state. If we
    fed `new_player` into the opponent's update instead of `player`, the
    two sides would disagree about what the match was "about".
    """
    new_player = update_rating_period(
        player, [MatchResult(opponent=opponent, score=score)], tau
    )
    new_opponent = update_rating_period(
        opponent, [MatchResult(opponent=player, score=1.0 - score)], tau
    )
    return new_player, new_opponent


def conservative_score(r: Rating) -> float:
    """
    Lower ~95% credible bound `r - 2·RD`. Mirrors the frontend and the
    `user_movies.conservative_score` column used for leaderboard order.
    """
    return r.rating - 2.0 * r.rd
