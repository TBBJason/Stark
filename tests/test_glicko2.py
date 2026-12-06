"""
Server-side Glicko-2 reference tests.

The Glickman 2013 worked example is the contract between
`frontend/src/glicko2.js` and `app/glicko2.py`. If either side's output
drifts from the fixture, guest-match replay at signup will produce a
different leaderboard than the user saw — see ADR-005 and ADR-008.

Tolerance:
- rating within 0.01
- RD within 0.01
- volatility within 0.0001
"""

import unittest

from app.glicko2 import (
    DEFAULT_RATING,
    DEFAULT_RD,
    DEFAULT_VOLATILITY,
    MatchResult,
    Rating,
    conservative_score,
    new_rating,
    update_pair,
    update_rating_period,
)


class GlickmanFixtureTests(unittest.TestCase):
    """The canonical worked example from Glickman's 2013 paper."""

    def test_three_opponents_one_period(self) -> None:
        player = Rating(rating=1500, rd=200, volatility=0.06)
        results = [
            MatchResult(Rating(rating=1400, rd=30, volatility=0.06), 1),
            MatchResult(Rating(rating=1550, rd=100, volatility=0.06), 0),
            MatchResult(Rating(rating=1700, rd=300, volatility=0.06), 0),
        ]
        updated = update_rating_period(player, results, tau=0.5)
        self.assertAlmostEqual(updated.rating, 1464.06, delta=0.01)
        self.assertAlmostEqual(updated.rd, 151.52, delta=0.01)
        self.assertAlmostEqual(updated.volatility, 0.05999, delta=0.0001)


class EmptyPeriodTests(unittest.TestCase):
    """Glickman step 6: RD grows when the player sits out a period."""

    def test_rd_inflates_rating_unchanged(self) -> None:
        player = Rating(rating=1500, rd=100, volatility=0.06)
        updated = update_rating_period(player, [], tau=0.5)
        self.assertEqual(updated.rating, player.rating)  # rating unchanged
        self.assertGreater(updated.rd, player.rd)  # uncertainty grew
        self.assertEqual(updated.volatility, player.volatility)


class PairUpdateTests(unittest.TestCase):
    """
    `update_pair` is the hot path in the matchup endpoint — a single
    head-to-head. Sanity-check the symmetries we rely on.
    """

    def test_winner_rating_goes_up_loser_down(self) -> None:
        a = new_rating()
        b = new_rating()
        new_a, new_b = update_pair(a, b, score=1)
        self.assertGreater(new_a.rating, a.rating)
        self.assertLess(new_b.rating, b.rating)

    def test_draw_between_equals_is_a_wash(self) -> None:
        a = new_rating()
        b = new_rating()
        new_a, new_b = update_pair(a, b, score=0.5)
        # Equal ratings + draw → ratings unchanged, RD tightens equally.
        self.assertAlmostEqual(new_a.rating, a.rating, delta=1e-6)
        self.assertAlmostEqual(new_b.rating, b.rating, delta=1e-6)
        self.assertLess(new_a.rd, a.rd)
        self.assertAlmostEqual(new_a.rd, new_b.rd, delta=1e-6)

    def test_symmetry_swap_sides(self) -> None:
        """Swapping which side is `player` with inverse score → same result."""
        a = new_rating()
        b = Rating(rating=1700, rd=200, volatility=0.06)
        new_a_1, new_b_1 = update_pair(a, b, score=1)
        # Flip: feed b as player with the inverse score.
        new_b_2, new_a_2 = update_pair(b, a, score=0)
        self.assertAlmostEqual(new_a_1.rating, new_a_2.rating, delta=1e-6)
        self.assertAlmostEqual(new_a_1.rd, new_a_2.rd, delta=1e-6)
        self.assertAlmostEqual(new_b_1.rating, new_b_2.rating, delta=1e-6)
        self.assertAlmostEqual(new_b_1.rd, new_b_2.rd, delta=1e-6)


class DefaultsTests(unittest.TestCase):
    def test_new_rating_matches_adr_005(self) -> None:
        r = new_rating()
        self.assertEqual(r.rating, DEFAULT_RATING)
        self.assertEqual(r.rd, DEFAULT_RD)
        self.assertEqual(r.volatility, DEFAULT_VOLATILITY)

    def test_conservative_score_formula(self) -> None:
        r = new_rating()
        self.assertEqual(conservative_score(r), r.rating - 2 * r.rd)
        self.assertEqual(conservative_score(r), 800.0)  # ADR-005 default


if __name__ == "__main__":
    unittest.main()
