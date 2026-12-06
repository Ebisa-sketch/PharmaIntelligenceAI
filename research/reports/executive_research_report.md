# PharmaIntelligence AI — Consolidated Research & Benchmark Report

Generated directly from measured experiment artifacts under `research/results/`.

## 1. Empirical ML Evaluation (`forecasting/evaluation_summary.json`)

- **7-Day ATC Demand Forecaster** (`holdout_samples=3338`): `RMSE=20.1346`, `MAE=11.2228`, `WAPE=0.2035`, `R²=0.9155` (`PASS`).
- **Stockout Risk Classifier** (`holdout_samples=176`): `Precision=0.625`, `Recall=1.0`, `F1=0.7692`, `ROC-AUC=1.0`, `Brier=0.0087` (`PASS`).

## 2. Optimization Stress Benchmarks

| Stress Scenario | Metric | Heuristic Baseline | Optimized MILP | Improvement (%) |
|---|---|---:|---:|---:|
| Cold-Chain Excursion (Expiry) | `total_service_level` | 0.9491 | 1.0 | 5.36% |
| Cold-Chain Excursion (Expiry) | `total_stockout_events` | 7.0 | 0.0 | 100.0% |
| Cold-Chain Excursion (Expiry) | `total_expired_units` | 44.0 | 0.0 | 100.0% |
| Cold-Chain Excursion (Expiry) | `total_operational_cost` | 17544.0 | 14384.0 | 18.01% |
| Epidemic Demand Surge (Stockout) | `total_service_level` | 0.6584 | 0.8125 | 23.41% |
| Epidemic Demand Surge (Stockout) | `total_stockout_events` | 50.0 | 27.0 | 46.0% |
| Epidemic Demand Surge (Stockout) | `total_expired_units` | 0.0 | 0.0 | 0.0% |
| Epidemic Demand Surge (Stockout) | `total_operational_cost` | 83046.0 | 50411.4 | 39.3% |
| Corridor Shutdown (Redistribution) | `total_service_level` | 0.8019 | 0.9111 | 13.62% |
| Corridor Shutdown (Redistribution) | `total_stockout_events` | 29.0 | 13.0 | 55.17% |
| Corridor Shutdown (Redistribution) | `total_expired_units` | 0.0 | 0.0 | 0.0% |
| Corridor Shutdown (Redistribution) | `total_operational_cost` | 31111.0 | 19743.0 | 36.54% |
