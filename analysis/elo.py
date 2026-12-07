"""
Minimal Elo implementation for the Elo-vs-Glicko-2 comparison harness.

Deliberately small. Elo is a two-parameter system (K, rating scale) with
no notion of uncertainty — that's the whole point of comparing it to
Glicko-2, which models RD and volatility explicitly. If Glicko-2's extra
machinery buys nothing on this data, the Elo baseline will say so.

Conventions (all match standard chess practice):
- Initial rating: 1500. Same as Glicko-2 so the two systems start from
  the same prior and comparisons stay apples-to-apples.
- Rating scale: 400 (one 400-point gap ≈ 10× expected win odds).
- K-factor: the tunable lever. 32 is standard chess; high K learns fast
  but gets noisy, low K is stable but slow. The harness sweeps it.

Pure functions, no state. Each call to `update_pair_elo` returns new
ratings for both sides; the caller holds the array.
"""

from __future__ import annotations

import math

DEFAULT_ELO_RATING = 1500.0
ELO_RATING_SCALE = 400.0
DEFAULT_K = 32.0


def expected_elo(rating_a: float, rating_b: float) -> float:
    """
    P(A beats B) under Elo. Logistic over the scaled rating difference.

    Elo uses base 10 by convention (rather than natural log) so the
    400-point rule holds: if A is 400 points above B, A is expected to
    win 10× as often as B.
    """
    return 1.0 / (1.0 + math.pow(10.0, (rating_b - rating_a) / ELO_RATING_SCALE))


def update_pair_elo(
    rating_a: float,
    rating_b: float,
    score: float,
    k: float = DEFAULT_K,
) -> tuple[float, float]:
    """
    One head-to-head Elo update.

    `score` is from A's perspective: 1 won, 0 lost, 0.5 drew. B's
    symmetric score is handled internally. Returns `(new_a, new_b)`.

    The symmetry invariant — Elo is zero-sum: whatever A gains, B
    loses. The harness tests confirm this holds numerically.
    """
    expected_a = expected_elo(rating_a, rating_b)
    delta = k * (score - expected_a)
    return rating_a + delta, rating_b - delta
