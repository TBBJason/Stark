"""
Sanity tests for the Elo baseline implementation.

Not meant to cover Elo exhaustively — covers the properties we rely on
in the comparison harness (`analysis/compare_elo_glicko.py`): zero-sum
updates, expected-score symmetry, the 400-point 10:1 rule, winner-up
/ loser-down direction.
"""

import math
import unittest

from analysis.elo import (
    DEFAULT_ELO_RATING,
    DEFAULT_K,
    ELO_RATING_SCALE,
    expected_elo,
    update_pair_elo,
)


class ExpectedScoreTests(unittest.TestCase):
    def test_equal_ratings_fifty_fifty(self) -> None:
        self.assertAlmostEqual(expected_elo(1500, 1500), 0.5, delta=1e-9)

    def test_symmetry(self) -> None:
        self.assertAlmostEqual(
            expected_elo(1600, 1500) + expected_elo(1500, 1600),
            1.0,
            delta=1e-9,
        )

    def test_400_point_rule(self) -> None:
        """A 400-point gap should give the higher-rated player 10:1 odds.
        That's the design constant that fixes the Elo rating scale."""
        p = expected_elo(1900, 1500)
        odds = p / (1.0 - p)
        self.assertAlmostEqual(odds, 10.0, delta=1e-6)


class UpdatePairTests(unittest.TestCase):
    def test_zero_sum(self) -> None:
        """Whatever the winner gains the loser loses. Elo is strictly
        zero-sum; the harness assumes this to avoid a running total."""
        new_a, new_b = update_pair_elo(1500, 1500, score=1, k=DEFAULT_K)
        self.assertAlmostEqual((new_a - 1500) + (new_b - 1500), 0.0, delta=1e-9)

    def test_winner_up_loser_down(self) -> None:
        new_a, new_b = update_pair_elo(1500, 1500, score=1, k=DEFAULT_K)
        self.assertGreater(new_a, 1500)
        self.assertLess(new_b, 1500)

    def test_draw_between_equals_no_change(self) -> None:
        new_a, new_b = update_pair_elo(1500, 1500, score=0.5, k=DEFAULT_K)
        self.assertAlmostEqual(new_a, 1500, delta=1e-9)
        self.assertAlmostEqual(new_b, 1500, delta=1e-9)

    def test_expected_win_still_moves_rating(self) -> None:
        """A 1800 beating a 1500 moves less than a 1500 beating a 1800."""
        strong_wins, _ = update_pair_elo(1800, 1500, score=1, k=DEFAULT_K)
        upset_wins, _ = update_pair_elo(1500, 1800, score=1, k=DEFAULT_K)
        strong_gain = strong_wins - 1800
        upset_gain = upset_wins - 1500
        self.assertGreater(upset_gain, strong_gain)


class ConstantsTests(unittest.TestCase):
    def test_default_rating_matches_glicko(self) -> None:
        """Sharing the prior keeps the Elo-vs-Glicko comparison fair."""
        from app.glicko2 import DEFAULT_RATING as GLICKO_DEFAULT
        self.assertEqual(DEFAULT_ELO_RATING, GLICKO_DEFAULT)

    def test_rating_scale_is_400(self) -> None:
        self.assertEqual(ELO_RATING_SCALE, 400.0)


if __name__ == "__main__":
    unittest.main()
