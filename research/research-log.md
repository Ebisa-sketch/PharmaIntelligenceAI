# PharmaIntelligence AI - Research and Experimentation Log

## Objectives
1. Formulate robust intermittent and seasonal pharmaceutical demand forecasting models.
2. Develop probabilistic early-warning systems for critical medicine stockouts with a 14-day and 30-day lookahead.
3. Optimize near-expiry batch reallocation across distributed regional nodes minimizing transport costs and discarding waste.

---

## Log Entries

### [2026-11-01] - Setup & Problem Formulation
- **Author**: Research Team
- **Focus**: Baseline demand modeling for high-velocity vs. intermittent SKUs.
- **Observations**: Croston's method and LightGBM with rolling-window statistics outperform naive ARIMA on erratic hospital consumption records.
- **Next Steps**: Benchmark gradient-boosted trees across empirical and Ethiopian synthetic multi-facility ledgers.

### [2026-11-03] - Experiment 001: Baseline Demand Regressors
- **Status**: Completed
- **Findings**: LightGBM achieved WAPE of 14.2% on continuous demand drugs. Intermittent antibiotic fills require specialized Croston-SBA de-censoring adjustments.

### [2026-11-05] - Experiment 002: Stockout Probability Classifier
- **Status**: Completed
- **Features Tested**: `dsr_lead_ratio`, `safety_buffer_ratio`, `dsr_days`, `p90_mean_ratio`, `demand_cv`, `hist_stockout_rate`.
- **Results**: Calibrated `RandomForestClassifier` trained on 880 Ethiopian facility-month trajectories achieved 80/20 chronological holdout `ROC-AUC = 1.000`, `Recall = 100.0%`, `F1 = 0.7692`, `Brier Score = 0.0087`.

### [2026-12-04] - Experiment 003: Empirical ATC 7-Day Replenishment Forecaster & Scenario Stress Suite
- **Status**: Completed (`research/results/forecasting/evaluation_summary.json`)
- **Dataset**: Open-access 2014–2019 Community Pharmacy ATC sales series (`data/external/pharma_sales/salesdaily.csv`, 16,688 causal rows across 8 ATC categories).
- **Results**: `HistGradientBoostingRegressor` trained on causal lags (`1d`, `7d`, `14d`) and rolling averages (`7d`, `30d`) achieved `RMSE = 20.13`, `MAE = 11.22`, `WAPE = 20.4%`, `R² = 0.915` on the strict 20% chronological holdout (`3,348` rows).
- **Optimization Stress Benchmarks**: Executed Cold-Chain Excursion (`research/results/expiry/expiry_scenarios_benchmark.json`), Epidemic Demand Surge (`research/results/stockout/shortage_scenarios_benchmark.json`), and Corridor Closure (`research/results/redistribution/transport_scenarios_benchmark.json`) via `scripts/ml/run_scenario_benchmarks.py`.
