# Experiment 001: Intermittent Demand De-censoring & Forecasting Comparison

- **Research Question:** RQ2 (Demand Forecasting under stockout censoring and intermittent dispensing)
- **Methodology:**
  1. Applies `DecensoringPreprocessor` (Rule-C01/C02 in-stock ratio `R = (T - S) / T` adjustment) and Syntetos-Boylan (`ADI = 1.32`, `CV² = 0.49`) categorization.
  2. Runs rolling-origin walk-forward backtesting (`compare_forecasting_models`) across statistical baselines (`moving_average`, `exponential_smoothing`), intermittent estimators (`croston_sba`), and adaptive ensembles (`ensemble`), plus ML lag regressors (`GradientBoostingDemandForecaster`, `SequenceMLPForecaster`).
- **Outputs:** `metrics.json` & `summary.md`.
