"""
Sanity tests for the offline backtest harness.

These are not Glicko-2 tests (those live in tests/test_glicko2.py).
They verify the harness around Glicko-2 behaves correctly: reproducibility,
scoring sign conventions, and that stronger signal data gets higher
log-likelihood than noisy data.
"""

import math
import unittest

from analysis.backtest import (
    DEFAULT_TAU_GRID,
    best_by_log_likelihood,
    score_tau,
    sweep,
)
from analysis.synthetic import generate_dataset, split_matches


class DatasetReproducibilityTests(unittest.TestCase):
    """Same seed should produce identical datasets so published numbers
    stay reproducible across re-runs."""

    def test_same_seed_same_dataset(self) -> None:
        a = generate_dataset(n_items=20, n_matches=200, beta=1.5, seed=42)
        b = generate_dataset(n_items=20, n_matches=200, beta=1.5, seed=42)
        self.assertTrue((a.true_quality == b.true_quality).all())
        self.assertEqual(a.matches, b.matches)

    def test_different_seeds_differ(self) -> None:
        a = generate_dataset(n_items=20, n_matches=200, beta=1.5, seed=1)
        b = generate_dataset(n_items=20, n_matches=200, beta=1.5, seed=2)
        self.assertFalse((a.true_quality == b.true_quality).all())


class SignalVsNoiseTests(unittest.TestCase):
    """High-β (near-deterministic) data should be easier to predict than
    low-β (noisy) data. If this isn't true, the harness is broken."""

    def test_high_beta_scores_better_than_low_beta(self) -> None:
        high_signal = generate_dataset(n_items=30, n_matches=1500, beta=3.0, seed=0)
        low_signal = generate_dataset(n_items=30, n_matches=1500, beta=0.5, seed=0)

        tr_h, te_h = split_matches(high_signal.matches, train_frac=0.8)
        tr_l, te_l = split_matches(low_signal.matches, train_frac=0.8)

        r_h = score_tau(tau=0.5, train_matches=tr_h, test_matches=te_h, n_items=30)
        r_l = score_tau(tau=0.5, train_matches=tr_l, test_matches=te_l, n_items=30)

        self.assertGreater(r_h.log_likelihood, r_l.log_likelihood)
        self.assertLess(r_h.brier, r_l.brier)
        self.assertGreater(r_h.accuracy, r_l.accuracy)


class SanityBoundsTests(unittest.TestCase):
    """Metric sanity: log-likelihood ≤ 0, Brier in [0, 1], accuracy in [0, 1]."""

    def test_metric_ranges(self) -> None:
        ds = generate_dataset(n_items=20, n_matches=500, beta=1.5, seed=7)
        tr, te = split_matches(ds.matches, train_frac=0.8)
        r = score_tau(tau=0.5, train_matches=tr, test_matches=te, n_items=20)

        self.assertLessEqual(r.log_likelihood, 0.0)
        self.assertGreaterEqual(r.brier, 0.0)
        self.assertLessEqual(r.brier, 1.0)
        self.assertGreaterEqual(r.accuracy, 0.0)
        self.assertLessEqual(r.accuracy, 1.0)

    def test_coin_flip_predictions_give_known_scores(self) -> None:
        """A completely uninformed predictor (P=0.5 everywhere) should
        score log(0.5) = -0.693 per match and Brier = 0.25."""
        # With zero training data, every item stays at the fresh prior,
        # and the P(A wins) function returns 0.5 for any identical
        # pair. Give it a few test matches and check the numbers.
        ds = generate_dataset(n_items=10, n_matches=200, beta=1.0, seed=3)
        _, te = split_matches(ds.matches, train_frac=0.0001)  # ~0 train
        r = score_tau(tau=0.5, train_matches=[], test_matches=te, n_items=10)
        self.assertAlmostEqual(r.log_likelihood, math.log(0.5), places=3)
        self.assertAlmostEqual(r.brier, 0.25, places=3)


class SweepTests(unittest.TestCase):
    """The grid sweep picks a τ; it had better be in the grid."""

    def test_sweep_covers_grid(self) -> None:
        ds = generate_dataset(n_items=20, n_matches=500, beta=1.5, seed=11)
        tr, te = split_matches(ds.matches, train_frac=0.8)
        results = sweep(train_matches=tr, test_matches=te, n_items=20)
        self.assertEqual(len(results), len(DEFAULT_TAU_GRID))
        taus = {r.tau for r in results}
        self.assertEqual(taus, set(DEFAULT_TAU_GRID))

        best = best_by_log_likelihood(results)
        self.assertIn(best.tau, DEFAULT_TAU_GRID)


if __name__ == "__main__":
    unittest.main()
