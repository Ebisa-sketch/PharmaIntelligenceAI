# Literature Review Matrix (`RQ1–RQ6`)

| Citation Key | Domain | Key Contribution | Application in PharmaIntelligence AI | Implemented Module(s) |
|---|---|---|---|---|
| `who2020shortages` | Health Supply Policy | Documents global essential-medicine shortage drivers, fragmented visibility, and emergency transfer governance | Clinical decision-support framing & tripartite approval workflow (RQ1, RQ5) | `backend/app/services/redistribution_service.py` |
| `croston1972forecasting` | Intermittent Demand | Separates non-zero demand size from inter-arrival interval | Baseline intermittent estimator for low-velocity SKUs (RQ2) | `ml/forecasting/statistical/intermittent_models.py` |
| `syntetos2005accuracy` | Demand Categorization | Introduces `ADI = 1.32` / `CV² = 0.49` taxonomy and SBA `(1 - alpha/2)` bias correction | Dynamic model dispatch + Croston-SBA engine (RQ2) | `backend/app/ml/syntetos_boylan.py`, `ml/forecasting/` |
| `hyndman2018forecasting` | Time-Series Validation | Formalizes rolling-origin CV, MASE, and interval coverage checks | Leak-free expanding-window backtester (RQ2) | `ml/evaluation/backtesting/rolling_origin.py` |
| `chen2016xgboost` | Gradient Boosting | Regularized tree ensembles over structured lag/rolling covariates | High-velocity demand forecasting & stockout scoring (RQ2, RQ3) | `ml/forecasting/machine_learning/gbr_forecaster.py` |
| `silver1998inventory` | Inventory Control | Reorder point, safety stock, lead-time buffering, and FEFO/FIFO queuing | Stockout Days-of-Stock-Remaining & FEFO PUSE models (RQ3, RQ4) | `ml/stockout/`, `ml/expiry/` |
| `lundberg2017unified` | Explainable AI | Cooperative game-theoretic SHAP attribution for tree models | Per-facility stockout risk attribution & clinical explanations (RQ6) | `ml/explainability/shap/tree_attribution.py` |
| `lim2021temporal` | Sequence Forecasting | Interpretable multi-horizon quantile prediction bounds (`P10`, `P50`, `P90`) | Probabilistic demand bands & conformal intervals (RQ2, RQ6) | `ml/explainability/uncertainty/conformal_intervals.py` |
