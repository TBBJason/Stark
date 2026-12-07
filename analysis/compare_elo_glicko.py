"""
Entry point: Elo vs Glicko-2 on synthetic preference data.

Run with:
    .venv/bin/python -m analysis.compare_elo_glicko

Writes:
    analysis/out/compare_elo_glicko/results.md
    analysis/out/compare_elo_glicko/comparison_vs_density.png
    analysis/out/compare_elo_glicko/comparison_stationary.png
    analysis/out/compare_elo_glicko/comparison_drifting.png

Question we're answering: given the same synthetic preference data,
does Glicko-2 (which models rating-deviation and volatility) actually
beat vanilla Elo (which doesn't)?

Hypothesis before running: Glicko-2 should win on sparse data (few
matches per item — RD matters because ratings are uncertain), tie on
dense data (both have had enough evidence to converge), and win under
non-stationary preferences (volatility helps). We test all three.

Methodology:
1. Generate datasets at a range of match densities (matches / n_items).
   For each density we run multiple seeds.
2. For each (density, seed) dataset:
   - Sweep Elo K over DEFAULT_K_GRID; keep the best K by log-likelihood.
     This gives Elo its fair shot — tuned-per-dataset.
   - Score Glicko-2 at τ=0.5 (ADR-005 default; the τ tuning experiment
     showed this value is approximately inert anyway).
3. Plot best-Elo vs. Glicko-2 on the same log-likelihood axis.
4. Repeat the whole thing with drift_sigma > 0 so the second chart
   shows the non-stationary regime.

Note on "best K": picking the best K per dataset is the standard
baseline-strength protocol. Reports should NOT compare "default Elo
K=32" to "tuned Glicko-2" — that's a straw baseline. If anything this
gives Elo the advantage because Glicko-2 isn't retuned per dataset.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from pathlib import Path

import matplotlib
import matplotlib.pyplot as plt

from analysis.backtest import (
    DEFAULT_K_GRID,
    BacktestResult,
    score_elo,
    score_tau,
)
from analysis.synthetic import generate_dataset, split_matches

matplotlib.use("Agg")


# Density sweep: matches per item. 2 is extremely sparse (barely
# enough for Glicko-2 to have signal); 50 is dense (both converge).
DENSITIES = (2, 5, 10, 20, 50)
N_ITEMS = 30
BETA = 1.5
TRAIN_FRAC = 0.8
N_SEEDS = 15
GLICKO_TAU = 0.5  # ADR-005 default — rendered inert by per-match periods

OUT_DIR = Path(__file__).resolve().parent / "out" / "compare_elo_glicko"


@dataclass(frozen=True)
class _Point:
    """One (density × regime) comparison point."""

    density: int
    n_matches: int
    drift_sigma: float
    glicko_ll_mean: float
    glicko_ll_std: float
    elo_best_ll_mean: float
    elo_best_ll_std: float
    best_elo_k_mode: float  # which K wins most often across seeds


def _best_elo(seeds: list[BacktestResult]) -> BacktestResult:
    """Pick the Elo result with the highest log-likelihood across the K grid."""
    return max(seeds, key=lambda r: r.log_likelihood)


def _run_point(*, density: int, drift_sigma: float) -> _Point:
    """Run the Elo-sweep + Glicko-2-τ=0.5 comparison for one density."""
    n_matches = density * N_ITEMS
    glicko_lls: list[float] = []
    elo_best_lls: list[float] = []
    elo_best_ks: list[float] = []

    for seed in range(N_SEEDS):
        ds = generate_dataset(
            n_items=N_ITEMS,
            n_matches=n_matches,
            beta=BETA,
            seed=seed,
            drift_sigma=drift_sigma,
        )
        train, test = split_matches(ds.matches, train_frac=TRAIN_FRAC)
        if not test:
            # Tiny density × small train_frac can leave an empty test set.
            continue

        glicko = score_tau(
            tau=GLICKO_TAU,
            train_matches=train,
            test_matches=test,
            n_items=N_ITEMS,
        )
        glicko_lls.append(glicko.log_likelihood)

        elo_results = [
            score_elo(
                k=k,
                train_matches=train,
                test_matches=test,
                n_items=N_ITEMS,
            )
            for k in DEFAULT_K_GRID
        ]
        best = _best_elo(elo_results)
        elo_best_lls.append(best.log_likelihood)
        elo_best_ks.append(best.tau)  # tau field reused for K

    return _Point(
        density=density,
        n_matches=n_matches,
        drift_sigma=drift_sigma,
        glicko_ll_mean=statistics.fmean(glicko_lls),
        glicko_ll_std=statistics.stdev(glicko_lls) if len(glicko_lls) > 1 else 0.0,
        elo_best_ll_mean=statistics.fmean(elo_best_lls),
        elo_best_ll_std=statistics.stdev(elo_best_lls) if len(elo_best_lls) > 1 else 0.0,
        best_elo_k_mode=statistics.mode(elo_best_ks),
    )


def _chart_single_regime(points: list[_Point], title: str, out_path: Path) -> None:
    """Elo (best K) vs Glicko-2 (τ=0.5) across match densities."""
    xs = [p.density for p in points]

    glicko_mean = [p.glicko_ll_mean for p in points]
    glicko_lo = [p.glicko_ll_mean - p.glicko_ll_std for p in points]
    glicko_hi = [p.glicko_ll_mean + p.glicko_ll_std for p in points]

    elo_mean = [p.elo_best_ll_mean for p in points]
    elo_lo = [p.elo_best_ll_mean - p.elo_best_ll_std for p in points]
    elo_hi = [p.elo_best_ll_mean + p.elo_best_ll_std for p in points]

    fig, ax = plt.subplots(figsize=(7.5, 4.8))
    ax.plot(xs, glicko_mean, marker="o", color="#1f2937", label="Glicko-2 (τ=0.5)")
    ax.fill_between(xs, glicko_lo, glicko_hi, alpha=0.15, color="#1f2937")
    ax.plot(xs, elo_mean, marker="s", color="#dc2626", label="Elo (best K per dataset)")
    ax.fill_between(xs, elo_lo, elo_hi, alpha=0.15, color="#dc2626")

    ax.set_xlabel("match density (matches per item)")
    ax.set_ylabel("held-out log-likelihood (higher = better)")
    ax.set_title(title)
    ax.set_xscale("log")
    ax.grid(alpha=0.2, which="both")
    ax.legend(loc="lower right", fontsize=9)
    fig.tight_layout()
    fig.savefig(out_path, dpi=140)
    plt.close(fig)


def _chart_lift(points_stat: list[_Point], points_drift: list[_Point], out_path: Path) -> None:
    """Glicko-2 − Elo lift (log-likelihood) as a function of density, both regimes."""
    xs = [p.density for p in points_stat]
    lift_stat = [p.glicko_ll_mean - p.elo_best_ll_mean for p in points_stat]
    lift_drift = [p.glicko_ll_mean - p.elo_best_ll_mean for p in points_drift]

    fig, ax = plt.subplots(figsize=(7.5, 4.8))
    ax.axhline(0, color="#6b7280", linewidth=0.8)
    ax.plot(xs, lift_stat, marker="o", color="#1f2937", label="stationary preferences")
    ax.plot(xs, lift_drift, marker="s", color="#2563eb", label="drifting preferences (σ=0.02)")

    ax.set_xlabel("match density (matches per item)")
    ax.set_ylabel("Glicko-2 − Elo log-likelihood (positive = Glicko-2 wins)")
    ax.set_title("Where does Glicko-2's extra machinery pay off?")
    ax.set_xscale("log")
    ax.grid(alpha=0.2, which="both")
    ax.legend(loc="best", fontsize=9)
    fig.tight_layout()
    fig.savefig(out_path, dpi=140)
    plt.close(fig)


def _write_results_md(points_stat: list[_Point], points_drift: list[_Point], out_dir: Path) -> None:
    lines = [
        "# Elo vs Glicko-2 — Comparison Results",
        "",
        "Generated by `python -m analysis.compare_elo_glicko`. Fully",
        "deterministic given the seeds / knobs at the top of that module.",
        "",
        "## Question",
        "",
        "On the same synthetic pairwise-preference data, does Glicko-2 —",
        "which models rating deviation (RD) and volatility — actually beat",
        "vanilla Elo? And if so, where (sparse vs dense data, stationary",
        "vs drifting preferences)?",
        "",
        "## Setup",
        "",
        f"- {N_ITEMS}-item catalogue, Bradley-Terry β={BETA}, {N_SEEDS} seeds per point.",
        f"- Match density sweep: {', '.join(str(d) for d in DENSITIES)} matches per item.",
        f"- Train / test split: {int(TRAIN_FRAC * 100)}% / {int((1 - TRAIN_FRAC) * 100)}%, chronological.",
        f"- Glicko-2 fixed at τ = {GLICKO_TAU} (ADR-005 default; the τ-tuning",
        "  experiment showed τ is approximately inert under per-match rating",
        "  periods, so sweeping it adds nothing here).",
        f"- Elo swept K ∈ {DEFAULT_K_GRID}, best K reported per dataset. This",
        "  gives Elo its strongest form — the comparison is not 'default Elo",
        "  vs tuned Glicko-2'.",
        "",
        "## Stationary preferences",
        "",
        "| density | glicko-2 LL | elo-best LL | lift (G−E) | best K (mode) |",
        "|---|---|---|---|---|",
    ]
    for p in points_stat:
        lift = p.glicko_ll_mean - p.elo_best_ll_mean
        lines.append(
            f"| {p.density} | "
            f"{p.glicko_ll_mean:.4f} ± {p.glicko_ll_std:.4f} | "
            f"{p.elo_best_ll_mean:.4f} ± {p.elo_best_ll_std:.4f} | "
            f"{lift:+.4f} | "
            f"{p.best_elo_k_mode:g} |"
        )

    lines += [
        "",
        "## Drifting preferences (σ = 0.02 per match)",
        "",
        "| density | glicko-2 LL | elo-best LL | lift (G−E) | best K (mode) |",
        "|---|---|---|---|---|",
    ]
    for p in points_drift:
        lift = p.glicko_ll_mean - p.elo_best_ll_mean
        lines.append(
            f"| {p.density} | "
            f"{p.glicko_ll_mean:.4f} ± {p.glicko_ll_std:.4f} | "
            f"{p.elo_best_ll_mean:.4f} ± {p.elo_best_ll_std:.4f} | "
            f"{lift:+.4f} | "
            f"{p.best_elo_k_mode:g} |"
        )

    lines += [
        "",
        "## Reading the charts",
        "",
        "- `comparison_stationary.png` — Elo (best K) vs Glicko-2 (τ=0.5)",
        "  across densities under stationary preferences.",
        "- `comparison_drifting.png` — same, with σ=0.02 drift per match.",
        "- `comparison_vs_density.png` — the lift chart (Glicko-2 − Elo). The",
        "  interesting story is in the sign and magnitude as density changes.",
        "",
        "## Interpretation hooks",
        "",
        "- Lift positive at low density = Glicko-2's RD modeling is paying",
        "  off while Elo's uncertainty is unmodeled.",
        "- Lift near zero at high density = both have converged; Glicko-2's",
        "  extra state isn't bought by the data.",
        "- Drift chart lift higher than stationary chart lift at the same",
        "  density = volatility is the extra lever Elo doesn't have.",
        "",
    ]
    (out_dir / "results.md").write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    print("Running stationary sweep...")
    stat = [_run_point(density=d, drift_sigma=0.0) for d in DENSITIES]
    print("Running drifting sweep (σ=0.02)...")
    drift = [_run_point(density=d, drift_sigma=0.02) for d in DENSITIES]

    _chart_single_regime(stat, "Stationary preferences", OUT_DIR / "comparison_stationary.png")
    _chart_single_regime(drift, "Drifting preferences (σ=0.02)", OUT_DIR / "comparison_drifting.png")
    _chart_lift(stat, drift, OUT_DIR / "comparison_vs_density.png")
    _write_results_md(stat, drift, OUT_DIR)

    print("\nStationary lift (Glicko-2 − Elo log-lik), by density:")
    for p in stat:
        lift = p.glicko_ll_mean - p.elo_best_ll_mean
        print(f"  density={p.density:3d}  lift={lift:+.4f}  (best K mode={p.best_elo_k_mode:g})")
    print("\nDrifting lift (Glicko-2 − Elo log-lik), by density:")
    for p in drift:
        lift = p.glicko_ll_mean - p.elo_best_ll_mean
        print(f"  density={p.density:3d}  lift={lift:+.4f}  (best K mode={p.best_elo_k_mode:g})")
    print(f"\nWrote {OUT_DIR}/results.md and 3 chart PNGs.")


if __name__ == "__main__":
    main()
