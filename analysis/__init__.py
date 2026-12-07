"""
Offline analysis for STARK: Glicko-2 parameter tuning and backtesting.

Does NOT run in the Vercel bundle (listed in .vercelignore). All scripts
here are run manually from the dev machine. They import `app.glicko2`
directly so the backtested implementation is byte-identical to what
ships in production.

Entry points:
- `python -m analysis.tune_tau_synthetic` — synthetic ground-truth sweep.
- `python -m analysis.tune_tau_stark` — replay the real DB match log.

Dependencies beyond the production stack: `matplotlib` (chart output).
Install with `pip install -r requirements-analysis.txt`.
"""
