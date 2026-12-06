# Methodology Synthesis for Ethiopian Healthcare Logistics

## 1. Tackling Censored & Intermittent Dispensing (RQ1, RQ2)
Public hospital stock ledgers frequently record zero dispensing during depleted periods. Treating censored zeroes as true zero patient demand suppresses downstream forecasts and causes recurring stockout spirals. PharmaIntelligence AI resolves this in two stages:
1. **5D Data Quality Index (`ml/data_quality/`):** Verifies schema integrity, bin-card reconciliation (`Closing = Opening + Receipts - Issues + Adjustments`), and multivariate outliers via `IsolationForest`.
2. **In-Stock Ratio De-censoring & Syntetos-Boylan Routing (`ml/forecasting/`):** Computes `R = (T - S) / T` to scale moderate stockouts (`y_adj = y_obs / R`) and impute severe stockouts, then routes SKUs by `(ADI, CV²)` across Gradient Boosted Regressors, Croston-SBA, and TSB models.

## 2. Early-Warning Risk, FEFO Salvage & MILP Optimization (RQ3–RQ5)
- **Stockout Risk (`ml/stockout/`):** Calibrated `RandomForestClassifier` scoring `dsr_lead_ratio`, `safety_buffer_ratio`, `dsr_days`, `p90_mean_ratio`, `demand_cv`, and `hist_stockout_rate` over facility lead times.
- **FEFO Expiry Prevention (`ml/expiry/`):** Sorts lots by remaining shelf life (`T_1 <= T_2 <= ...`) to compute Projected Unused Stock at Expiry (`PUSE`) and prioritize at-risk surplus lots for transfer.
- **Lateral Redistribution (`optimization/` & `backend/app/ml/redistribution_optimizer.py`):** Google OR-Tools MILP pairs donor surplus with recipient deficits under cold-chain, road distance, and minimum safety-stock protections.

## 3. Clinical Explainability & Reproducibility (RQ6)
Local feature attribution (`TreeAttributionExplainer`), split-conformal prediction intervals (`ConformalIntervalEstimator`), and natural-language clinical narratives (`ClinicalExplanationNarrator`) ensure pharmacists and regional directors audit the exact drivers behind every AI alert.
