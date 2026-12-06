# Experiment 003: Empirical ATC 7-Day Replenishment Forecaster & Scenario Stress Suite

- **Research Questions:** RQ2 (Causal Lag Forecasting), RQ4 (FEFO Expiry Prevention), & RQ5 (Optimization Stress Resilience)
- **Methodology:**
  1. Trains & evaluates the empirical ATC 7-day replenishment `HistGradientBoostingRegressor` on `data/external/pharma_sales/salesdaily.csv` using strict chronological holdout.
  2. Benchmarks FEFO vs FIFO wastage reduction via `FEFOQueueComparator`.
  3. Runs Cold-Chain Excursion, Epidemic Surge, and Transport Corridor Shutdown optimization scenarios via `scripts/ml/run_scenario_benchmarks.py`.
- **Outputs:** `metrics.json` & `summary.md`.
