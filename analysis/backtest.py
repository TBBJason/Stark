"""
Glicko-2 replay engine and out-of-sample scoring for τ tuning.

The function `score_tau` is the one metric that matters:
  1. Initialise fresh ratings for every item.
  2. Replay `train_matches` through `app.glicko2.update_pair` with the
     given τ. Each match is its own rating period (ADR-005).
  3. For each test match, use pre-match state to compute the predicted
     probability that A beats B via `_expected_score` on the Glicko-2
     scale.
  4. Score predictions with log-likelihood (higher = better) and Brier
     (lower = better). Report both; log-likelihood is strictly proper and
     the quant-standard choice. Brier is bounded and easier to eyeball.

Why not reimplement Glicko-2 here: the entire point is to tune the
system that ships. Any reimplementation introduces a parity risk
(ADR-005 specifically warns about this). The backtest imports
`app.glicko2` directly.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.glicko2 import (
    DEFAULT_RATING,
    GLICKO2_SCALE,
    Rating,
    _expected_score,  # noqa: F401 — needed for the prediction step
    new_rating,
    update_pair,
)
from analysis.synthetic import SyntheticMatch


@dataclass(frozen=True)
class BacktestResult:
    """Scored prediction quality for one (τ, dataset) pair."""

    tau: float
    log_likelihood: float  # sum over test matches / n_test. Higher = better.
    brier: float  # mean squared error between P(A) and outcome. Lower = better.
    accuracy: float  # fraction where argmax(P) matches observed winner.
    n_train: int
    n_test: int


def _predict_prob_a_wins(a: Rating, b: Rating) -> float:
    """
    P(A beats B) under Glicko-2 pre-match state.

    Glicko-2's expected-score step uses one side's µ and the OTHER
    side's (µ, φ), then combines with g(φ). For a two-player match with
    both sides' uncertainties mattering symmetrically, the standard
    treatment folds both RDs into the g() applied to the *difference*.
    Concretely: expected score for A against B uses
        g(sqrt(φ_A² + φ_B²))
    not g(φ_B). The expected-score function in `app.glicko2` takes
    `phi_j` so we pass the combined φ here.
    """
    # Convert to Glicko-2 internal scale.
    mu_a = (a.rating - DEFAULT_RATING) / GLICKO2_SCALE
    phi_a = a.rd / GLICKO2_SCALE
    mu_b = (b.rating - DEFAULT_RATING) / GLICKO2_SCALE
    phi_b = b.rd / GLICKO2_SCALE
    combined_phi = math.sqrt(phi_a * phi_a + phi_b * phi_b)
    # g(φ) and the logistic are already in `app.glicko2`. We inline the
    # expected-score formula with the combined φ instead of using the
    # module's `_expected_score` directly because that one takes a
    # single opponent φ; here we want the symmetric two-sided version.
    g = 1.0 / math.sqrt(1.0 + (3.0 * combined_phi * combined_phi) / (math.pi * math.pi))
    return 1.0 / (1.0 + math.exp(-g * (mu_a - mu_b)))


def score_tau(
    *,
    tau: float,
    train_matches: list[SyntheticMatch],
    test_matches: list[SyntheticMatch],
    n_items: int,
) -> BacktestResult:
    """
    Backtest one τ. Replay `train_matches` with that τ; score predictions
    on `test_matches`.

    Returns `BacktestResult` with the three metrics so callers can plot
    the full frontier.
    """
    if not test_matches:
        raise ValueError("test_matches must be non-empty.")

    # Fresh ratings for every item in the catalogue.
    ratings: list[Rating] = [new_rating() for _ in range(n_items)]

    # Replay train.
    for match in train_matches:
        a, b = ratings[match.item_a], ratings[match.item_b]
        # update_pair expects `score` from the player's perspective.
        # outcome = 1 means A won, so A's score is 1.
        new_a, new_b = update_pair(a, b, score=float(match.outcome), tau=tau)
        ratings[match.item_a] = new_a
        ratings[match.item_b] = new_b

    # Score test. We don't update ratings during test — the metric is
    # "how well did training predict the next-match outcome", not "how
    # fast does Glicko adapt".
    log_lik = 0.0
    brier = 0.0
    correct = 0
    # Small epsilon to avoid log(0) in degenerate cases (shouldn't
    # happen for sensible τ + non-trivial catalogue, but belt-and-
    # braces).
    EPS = 1e-9
    for match in test_matches:
        p_a = _predict_prob_a_wins(ratings[match.item_a], ratings[match.item_b])
        if match.outcome == 1:
            log_lik += math.log(max(p_a, EPS))
            brier += (1.0 - p_a) ** 2
            if p_a >= 0.5:
                correct += 1
        else:
            log_lik += math.log(max(1.0 - p_a, EPS))
            brier += p_a ** 2
            if p_a < 0.5:
                correct += 1

    n_test = len(test_matches)
    return BacktestResult(
        tau=tau,
        log_likelihood=log_lik / n_test,
        brier=brier / n_test,
        accuracy=correct / n_test,
        n_train=len(train_matches),
        n_test=n_test,
    )


# Published guidance (Glickman 2013) is τ in [0.3, 1.2]. The 0.5 default
# in ADR-005 is the midpoint anchor. The grid below extends a touch
# wider at the top end so we can see the curve past the recommended
# range.
DEFAULT_TAU_GRID = (0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 1.0, 1.2, 1.5)


def sweep(
    *,
    train_matches: list[SyntheticMatch],
    test_matches: list[SyntheticMatch],
    n_items: int,
    tau_grid: tuple[float, ...] = DEFAULT_TAU_GRID,
) -> list[BacktestResult]:
    """Run `score_tau` across a grid. Caller picks the best by metric."""
    return [
        score_tau(
            tau=tau,
            train_matches=train_matches,
            test_matches=test_matches,
            n_items=n_items,
        )
        for tau in tau_grid
    ]


def best_by_log_likelihood(results: list[BacktestResult]) -> BacktestResult:
    """Pick the τ (or K) with the highest held-out log-likelihood."""
    if not results:
        raise ValueError("Nothing to pick from.")
    return max(results, key=lambda r: r.log_likelihood)


# ---- Elo comparison harness ------------------------------------------------


# Chess-K convention is 32; we also sweep around it so the comparison
# isn't forced into a bad K. Values span "fast-learning but noisy" (40)
# through "slow-but-stable" (16).
DEFAULT_K_GRID = (16.0, 20.0, 24.0, 32.0, 40.0)


def score_elo(
    *,
    k: float,
    train_matches: list[SyntheticMatch],
    test_matches: list[SyntheticMatch],
    n_items: int,
) -> BacktestResult:
    """
    Backtest one Elo K. Replays train matches, scores predictions on
    test. Same metric shape as `score_tau` so the two systems plot on
    the same axes without translation.

    `BacktestResult.tau` holds K here — the field name is a leftover of
    this being the Glicko-2 harness first. The comparison script names
    it correctly when it reports.
    """
    if not test_matches:
        raise ValueError("test_matches must be non-empty.")

    from analysis.elo import (
        DEFAULT_ELO_RATING,
        expected_elo,
        update_pair_elo,
    )

    ratings = [DEFAULT_ELO_RATING] * n_items

    for match in train_matches:
        new_a, new_b = update_pair_elo(
            ratings[match.item_a],
            ratings[match.item_b],
            score=float(match.outcome),
            k=k,
        )
        ratings[match.item_a] = new_a
        ratings[match.item_b] = new_b

    log_lik = 0.0
    brier = 0.0
    correct = 0
    EPS = 1e-9
    for match in test_matches:
        p_a = expected_elo(ratings[match.item_a], ratings[match.item_b])
        if match.outcome == 1:
            log_lik += math.log(max(p_a, EPS))
            brier += (1.0 - p_a) ** 2
            if p_a >= 0.5:
                correct += 1
        else:
            log_lik += math.log(max(1.0 - p_a, EPS))
            brier += p_a ** 2
            if p_a < 0.5:
                correct += 1

    n_test = len(test_matches)
    return BacktestResult(
        tau=k,  # reused field; caller knows the semantics
        log_likelihood=log_lik / n_test,
        brier=brier / n_test,
        accuracy=correct / n_test,
        n_train=len(train_matches),
        n_test=n_test,
    )


def sweep_elo(
    *,
    train_matches: list[SyntheticMatch],
    test_matches: list[SyntheticMatch],
    n_items: int,
    k_grid: tuple[float, ...] = DEFAULT_K_GRID,
) -> list[BacktestResult]:
    """Sweep Elo K across the standard grid."""
    return [
        score_elo(
            k=k,
            train_matches=train_matches,
            test_matches=test_matches,
            n_items=n_items,
        )
        for k in k_grid
    ]
