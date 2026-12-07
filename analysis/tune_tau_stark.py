"""
STARK DB replay — the honest coda to the synthetic experiments.

Run with:
    .venv/bin/python -m analysis.tune_tau_stark

Writes:
    analysis/out/tune_tau_stark/results.md

Pulls `glicko_matches` from the production Neon DB, groups by user,
and backtests each user's match log independently. Why per-user:
production ratings are per-(user, movie), so pooling across users
blends identities and collapses the exact per-user uncertainty tracking
that Glicko-2 is being evaluated on. The pooled version of this
script gave Elo a huge false win because Glicko-2 was claiming high
confidence in one user's taste when the next match came from a
different user.

This is NOT the headline artifact. Expect noisy results while the
match log is small; the number exists to track progress as the log
grows, not to adjudicate between τ values today.

If you're reviewing this for signal, start with:
    analysis/out/compare_elo_glicko/results.md
and only come here for the "method validates on real data" claim.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import select

from analysis.backtest import (
    DEFAULT_K_GRID,
    DEFAULT_TAU_GRID,
    score_elo,
    score_tau,
)
from analysis.synthetic import SyntheticMatch, split_matches
from app.database import SessionLocal
from app.models import GlickoMatch

OUT_DIR = Path(__file__).resolve().parent / "out" / "tune_tau_stark"
TRAIN_FRAC = 0.8

# A user needs at least this many matches to be eligible for backtesting:
# enough to leave a non-empty train AND test split. At TRAIN_FRAC=0.8 and
# MIN_MATCHES_PER_USER=5 we guarantee ≥4 train and ≥1 test.
MIN_MATCHES_PER_USER = 5


@dataclass(frozen=True)
class _UserSnapshot:
    """One user's isolated match log in SyntheticMatch form.

    Ratings in production are per-(user, movie), so each user is its
    own independent backtest problem. Pooling across users (as the
    original version of this script did) blends identities and
    collapses Glicko-2's per-user uncertainty tracking — the exact
    thing being evaluated.
    """

    user_id: int
    matches: list[SyntheticMatch]
    n_items: int  # movies this user has touched


def _load_per_user_from_db() -> list[_UserSnapshot]:
    """Group the live `glicko_matches` log by user, in chronological
    order within each user, with dense per-user item indices."""
    db = SessionLocal()
    try:
        rows = db.execute(
            select(GlickoMatch)
            .where(GlickoMatch.outcome.in_(("a", "b")))
            .order_by(GlickoMatch.user_id.asc(), GlickoMatch.created_at.asc())
        ).scalars().all()

        if not rows:
            return []

        by_user: dict[int, list[GlickoMatch]] = defaultdict(list)
        for row in rows:
            by_user[row.user_id].append(row)

        snapshots: list[_UserSnapshot] = []
        for user_id, user_rows in by_user.items():
            # Dense per-user item index — only movies this user touched.
            seen: dict[int, int] = {}
            for r in user_rows:
                for mid in (r.movie_a_id, r.movie_b_id):
                    if mid not in seen:
                        seen[mid] = len(seen)

            matches = [
                SyntheticMatch(
                    item_a=seen[r.movie_a_id],
                    item_b=seen[r.movie_b_id],
                    outcome=1 if r.outcome == "a" else 0,
                )
                for r in user_rows
            ]
            snapshots.append(
                _UserSnapshot(
                    user_id=user_id,
                    matches=matches,
                    n_items=len(seen),
                )
            )

        return snapshots
    finally:
        db.close()


def _aggregate_log_likelihood(
    snapshots: list[_UserSnapshot],
    scorer,  # fn(train, test, n_items) -> BacktestResult
) -> tuple[float, int, int]:
    """Weighted-average log-likelihood across eligible users.

    Weighted by each user's test-match count — a user with 10 held-out
    matches contributes 10× what a user with 1 does. Returns the
    aggregate log-likelihood, total matches scored, and number of
    eligible users.
    """
    total_sum_ll = 0.0
    total_n_test = 0
    eligible = 0
    for snap in snapshots:
        if len(snap.matches) < MIN_MATCHES_PER_USER:
            continue
        train, test = split_matches(snap.matches, train_frac=TRAIN_FRAC)
        if not train or not test:
            continue
        r = scorer(train=train, test=test, n_items=snap.n_items)
        # score_* returns MEAN log-likelihood over the test set, so
        # reconstruct the sum before pooling. Otherwise users with
        # fewer test matches would be over-weighted.
        total_sum_ll += r.log_likelihood * len(test)
        total_n_test += len(test)
        eligible += 1
    if total_n_test == 0:
        return float("nan"), 0, 0
    return total_sum_ll / total_n_test, total_n_test, eligible


def _write_results_md(
    snap: _DbSnapshot,
    tau_results: list[BacktestResult],
    elo_results: list[BacktestResult],
) -> None:
    lines = [
        "# STARK DB Replay — Live Audit Log",
        "",
        "Generated by `python -m analysis.tune_tau_stark`. Reads the real",
        "`glicko_matches` table from the Neon database named in `.env`.",
        "",
        "## Live dataset",
        "",
        f"- **Total matches in log**: {len(snap.matches)}",
        f"- **Distinct movies touched**: {snap.n_items}",
        f"- **Train / test split**: {int(TRAIN_FRAC * 100)}% / "
        f"{int((1 - TRAIN_FRAC) * 100)}% chronological",
        "",
    ]

    if not snap.matches:
        lines += [
            "## No data yet",
            "",
            "The `glicko_matches` table is empty. Either no user has submitted",
            "a pick yet, or the DB is a fresh branch. Have a user play a few",
            "matchups and re-run.",
            "",
        ]
        OUT_DIR.mkdir(parents=True, exist_ok=True)
        (OUT_DIR / "results.md").write_text("\n".join(lines), encoding="utf-8")
        return

    n_test = max(1, len(snap.matches) - int(len(snap.matches) * TRAIN_FRAC))
    lines += [
        "## Honest caveat",
        "",
        f"With only {len(snap.matches)} matches in the log ({n_test} held",
        "out), **every number below has wide error bars** and the ordering of",
        "τ values is not statistically meaningful. ADR-013's synthetic result",
        "is the headline artifact; this file exists to:",
        "",
        "1. Prove the harness runs end-to-end against the real DB.",
        "2. Baseline the real log so later re-runs can measure progress as",
        "   the match count grows.",
        "",
        "## Per-τ (Glicko-2)",
        "",
        "| τ | log-likelihood | Brier | accuracy |",
        "|---|---|---|---|",
    ]
    best_tau = max(tau_results, key=lambda r: r.log_likelihood)
    for r in tau_results:
        marker = " ◀ best" if r.tau == best_tau.tau else ""
        lines.append(
            f"| {r.tau} | {r.log_likelihood:.4f} | {r.brier:.4f} | "
            f"{r.accuracy:.4f} |{marker}"
        )

    lines += [
        "",
        "## Per-K (Elo baseline)",
        "",
        "| K | log-likelihood | Brier | accuracy |",
        "|---|---|---|---|",
    ]
    best_elo = max(elo_results, key=lambda r: r.log_likelihood)
    for r in elo_results:
        marker = " ◀ best" if r.tau == best_elo.tau else ""
        lines.append(
            f"| {r.tau:g} | {r.log_likelihood:.4f} | {r.brier:.4f} | "
            f"{r.accuracy:.4f} |{marker}"
        )

    lift = best_tau.log_likelihood - best_elo.log_likelihood
    lines += [
        "",
        "## Headline",
        "",
        f"- Best τ on real log: **{best_tau.tau}** (log-likelihood "
        f"{best_tau.log_likelihood:.4f})",
        f"- Best K Elo baseline: **{best_elo.tau:g}** (log-likelihood "
        f"{best_elo.log_likelihood:.4f})",
        f"- Lift (Glicko-2 − Elo): **{lift:+.4f}**",
        "",
        "Interpret these numbers as you would a trading strategy with 10",
        "fills: the direction may be correct, the magnitude is anyone's",
        "guess. Re-run as the log grows.",
        "",
    ]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "results.md").write_text("\n".join(lines), encoding="utf-8")


def _write_results_md(
    snapshots: list[_UserSnapshot],
    tau_sweep: list[tuple[float, float, int, int]],  # (tau, agg_ll, n_test, n_users)
    elo_sweep: list[tuple[float, float, int, int]],  # (k, agg_ll, n_test, n_users)
) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    total_matches = sum(len(s.matches) for s in snapshots)
    eligible_users = sum(
        1 for s in snapshots if len(s.matches) >= MIN_MATCHES_PER_USER
    )

    lines = [
        "# STARK DB Replay — Per-User Backtest",
        "",
        "Generated by `python -m analysis.tune_tau_stark`. Reads the real",
        "`glicko_matches` table from the Neon database named in `.env`.",
        "",
        "## Live dataset",
        "",
        f"- **Total users with matches**: {len(snapshots)}",
        f"- **Eligible users (≥ {MIN_MATCHES_PER_USER} matches)**: "
        f"{eligible_users}",
        f"- **Total matches across all users**: {total_matches}",
        f"- **Per-user chronological split**: {int(TRAIN_FRAC * 100)}% / "
        f"{int((1 - TRAIN_FRAC) * 100)}%",
        "",
        "## Per-user match counts",
        "",
        "| user_id | matches | distinct movies | eligible? |",
        "|---|---|---|---|",
    ]
    for snap in snapshots:
        eligible = "yes" if len(snap.matches) >= MIN_MATCHES_PER_USER else "no"
        lines.append(
            f"| {snap.user_id} | {len(snap.matches)} | {snap.n_items} | "
            f"{eligible} |"
        )

    lines += [
        "",
        "## Honest caveat",
        "",
        f"With {total_matches} total matches and only {eligible_users} user"
        f"{'s' if eligible_users != 1 else ''} meeting the "
        f"{MIN_MATCHES_PER_USER}-match floor, **every number below is",
        "essentially a placeholder**. Treat this as the apparatus running",
        "end-to-end against real data, not as evidence for τ selection.",
        "The synthetic Elo-vs-Glicko-2 result in",
        "`analysis/out/compare_elo_glicko/results.md` is the signal-bearing",
        "artifact.",
        "",
        "Re-run as the log grows — this script is cheap and the number",
        "stabilises long before the UI needs to care about τ.",
        "",
    ]

    if not tau_sweep:
        lines += [
            "## No eligible users yet",
            "",
            f"Nobody has recorded {MIN_MATCHES_PER_USER}+ matches. Pick more",
            "films in the Rank tab and re-run.",
            "",
        ]
        (OUT_DIR / "results.md").write_text("\n".join(lines), encoding="utf-8")
        return

    lines += [
        "## Per-τ (Glicko-2), weighted by per-user test-match count",
        "",
        "| τ | aggregate log-likelihood | test matches | eligible users |",
        "|---|---|---|---|",
    ]
    best_tau = max(tau_sweep, key=lambda t: t[1])
    for tau, ll, n_test, n_users in tau_sweep:
        marker = " ◀ best" if tau == best_tau[0] else ""
        lines.append(f"| {tau} | {ll:.4f} | {n_test} | {n_users} |{marker}")

    lines += [
        "",
        "## Per-K (Elo baseline)",
        "",
        "| K | aggregate log-likelihood | test matches | eligible users |",
        "|---|---|---|---|",
    ]
    best_elo = max(elo_sweep, key=lambda t: t[1])
    for k, ll, n_test, n_users in elo_sweep:
        marker = " ◀ best" if k == best_elo[0] else ""
        lines.append(f"| {k:g} | {ll:.4f} | {n_test} | {n_users} |{marker}")

    lift = best_tau[1] - best_elo[1]
    lines += [
        "",
        "## Headline (noisy)",
        "",
        f"- Best τ (Glicko-2): **{best_tau[0]}** at {best_tau[1]:.4f}",
        f"- Best K (Elo): **{best_elo[0]:g}** at {best_elo[1]:.4f}",
        f"- Lift (Glicko-2 − Elo): **{lift:+.4f}**",
        "",
        "Treat lift as a sign-only indicator at this scale. A positive value",
        "says Glicko-2's uncertainty modeling appears to help; a negative one",
        "says Elo is doing fine. Neither claim survives below ~100 held-out",
        "matches per user; we have far less than that.",
        "",
    ]
    (OUT_DIR / "results.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    snapshots = _load_per_user_from_db()

    if not snapshots:
        print("`glicko_matches` is empty.")
        _write_results_md([], [], [])
        return

    total = sum(len(s.matches) for s in snapshots)
    eligible = sum(1 for s in snapshots if len(s.matches) >= MIN_MATCHES_PER_USER)
    print(
        f"Loaded {total} matches across {len(snapshots)} users "
        f"({eligible} eligible with ≥{MIN_MATCHES_PER_USER} matches each)."
    )

    if eligible == 0:
        print("No eligible users. Collect more matches per user.")
        _write_results_md(snapshots, [], [])
        return

    # Sweep τ per-user, aggregate.
    tau_sweep: list[tuple[float, float, int, int]] = []
    for tau in DEFAULT_TAU_GRID:
        def _scorer(*, train, test, n_items, _tau=tau):
            return score_tau(
                tau=_tau,
                train_matches=train,
                test_matches=test,
                n_items=n_items,
            )
        agg_ll, n_test, n_users = _aggregate_log_likelihood(snapshots, _scorer)
        tau_sweep.append((tau, agg_ll, n_test, n_users))

    # Sweep Elo K per-user, aggregate.
    elo_sweep: list[tuple[float, float, int, int]] = []
    for k in DEFAULT_K_GRID:
        def _scorer(*, train, test, n_items, _k=k):
            return score_elo(
                k=_k,
                train_matches=train,
                test_matches=test,
                n_items=n_items,
            )
        agg_ll, n_test, n_users = _aggregate_log_likelihood(snapshots, _scorer)
        elo_sweep.append((k, agg_ll, n_test, n_users))

    _write_results_md(snapshots, tau_sweep, elo_sweep)

    best_tau = max(tau_sweep, key=lambda t: t[1])
    best_elo = max(elo_sweep, key=lambda t: t[1])
    print(
        f"\nBest τ = {best_tau[0]}  agg log-lik = {best_tau[1]:.4f}  "
        f"({best_tau[2]} test matches across {best_tau[3]} users)"
    )
    print(
        f"Best K Elo = {best_elo[0]:g}  agg log-lik = {best_elo[1]:.4f}"
    )
    print(f"Lift (Glicko-2 − Elo) = {best_tau[1] - best_elo[1]:+.4f}")
    print(f"\nWrote {OUT_DIR}/results.md.")


if __name__ == "__main__":
    main()
