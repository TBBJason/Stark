"""
Synthetic match generator for Glicko-2 backtesting.

Model:
- A catalogue of `n_items` items, each with a latent "true quality"
  q_i ~ Normal(mean=0, std=1). Think of q as the underlying preference
  signal that a Bradley-Terry / logistic model recovers.
- A single synthetic user — no need for multiple users because Glicko-2
  state is per-(user, item) and tuning τ is a per-user curve. A multi-
  user version just repeats the same computation and averages; it adds
  noise bars, not insight.
- The user generates `n_matches` head-to-head picks. Each match samples
  two distinct items uniformly at random. The winner is drawn from a
  Bradley-Terry model:
      P(A beats B) = sigmoid(beta * (q_A - q_B))
  `beta` controls noise. beta=1 ≈ chess-like; beta=3 ≈ very decisive;
  beta<1 ≈ noisy preferences. Default beta=1.5 matches the empirical
  "confident but not deterministic" feel of a human rating movies.

Why synthetic first (per the project's quant-DS resume framing):
- The real `glicko_matches` log has ~a dozen rows total right now.
  Tuning τ against twelve matches is meaningless. Synthetic gives
  thousands of matches against a known ground-truth q vector so we can
  measure τ's effect on prediction quality without noise floor.
- Once STARK accumulates real data, `analysis.tune_tau_stark` reruns
  the same backtest.engine on the audit log — zero re-implementation.

Deterministic: pass `seed` to reproduce a dataset exactly.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass(frozen=True)
class SyntheticMatch:
    """One head-to-head pick in the synthetic log.

    `outcome` is from A's perspective: 1 if A won, 0 if B won. Mirrors
    `glicko_matches.outcome` ('a' / 'b') without the string overhead.
    Keeping it as 0/1 lets backtest.py use `_expected_score` directly
    without a translation step.
    """

    item_a: int
    item_b: int
    outcome: int  # 1 or 0


@dataclass(frozen=True)
class SyntheticDataset:
    """One run of the generator — catalogue + match log.

    Under drift, `true_quality` is the FINAL quality vector (after all
    drift steps). Match outcomes along the way reflect the quality at
    their own timestep, not this final state. The field is still useful
    for sanity-checking convergence of the final ratings.
    """

    true_quality: np.ndarray  # shape (n_items,), final state
    matches: list[SyntheticMatch]
    seed: int
    beta: float
    drift_sigma: float = 0.0  # per-step std-dev of the quality random walk


def generate_dataset(
    *,
    n_items: int = 50,
    n_matches: int = 2000,
    beta: float = 1.5,
    seed: int = 0,
    drift_sigma: float = 0.0,
) -> SyntheticDataset:
    """
    Produce a reproducible synthetic preference dataset.

    Args:
        n_items: Catalogue size. 50 matches STARK's "personal favourites"
            scale. Larger values give denser Glicko graphs; smaller ones
            exaggerate sparse-pair effects.
        n_matches: Number of head-to-head picks. 2000 ≈ 40 picks per
            item on average at n_items=50, enough for ratings to
            converge and leave headroom for a held-out test split.
        beta: Bradley-Terry temperature. Higher = more deterministic
            preferences (good for stress-testing Glicko's recovery);
            lower = noisier (realistic for human mood variance).
        seed: PRNG seed. Fully determines outputs.
        drift_sigma: Per-step std-dev of the quality random walk. Zero
            (default) keeps preferences stationary and reproduces the
            original harness. Non-zero makes items drift over time —
            this is the regime where Glicko-2's τ (which governs how
            fast volatility σ can change) actually bites. Values
            around 0.01 at n_matches=2000 give drift on the order of
            the initial quality spread; 0.03+ swamps the signal.
    """
    if n_items < 2:
        raise ValueError("n_items must be at least 2.")
    if n_matches < 1:
        raise ValueError("n_matches must be positive.")
    if beta <= 0:
        raise ValueError("beta must be positive.")
    if drift_sigma < 0:
        raise ValueError("drift_sigma must be non-negative.")

    rng = np.random.default_rng(seed)
    quality = rng.normal(loc=0.0, scale=1.0, size=n_items)

    matches: list[SyntheticMatch] = []
    for _ in range(n_matches):
        # If we're drifting, step every item by an independent Normal
        # draw BEFORE this match is played, so the match reflects the
        # most recent quality.
        if drift_sigma > 0:
            quality = quality + rng.normal(loc=0.0, scale=drift_sigma, size=n_items)

        # Sample two distinct items uniformly without replacement.
        a, b = rng.choice(n_items, size=2, replace=False)
        p_a_wins = _sigmoid(beta * (quality[a] - quality[b]))
        outcome = 1 if rng.random() < p_a_wins else 0
        matches.append(SyntheticMatch(item_a=int(a), item_b=int(b), outcome=outcome))

    return SyntheticDataset(
        true_quality=quality,  # final state
        matches=matches,
        seed=seed,
        beta=beta,
        drift_sigma=drift_sigma,
    )


def _sigmoid(x: float) -> float:
    """Standard logistic. Clamp to avoid overflow in extreme cases."""
    if x > 50:
        return 1.0
    if x < -50:
        return 0.0
    return 1.0 / (1.0 + float(np.exp(-x)))


def split_matches(
    matches: list[SyntheticMatch],
    *,
    train_frac: float = 0.8,
) -> tuple[list[SyntheticMatch], list[SyntheticMatch]]:
    """
    Chronological train / test split. The backtest replays train matches
    to build per-item Glicko-2 state, then evaluates prediction quality
    on test matches whose outcomes it hasn't seen.

    Chronological (not random) matters: in production, STARK sees matches
    in order. A random split would leak information — the trained state
    would reflect items the test matches reveal.
    """
    if not 0 < train_frac < 1:
        raise ValueError("train_frac must be in (0, 1).")
    cutoff = int(len(matches) * train_frac)
    return matches[:cutoff], matches[cutoff:]
