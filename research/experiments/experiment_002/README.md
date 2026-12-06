# Experiment 002: Stockout Risk Classification & XAI Attribution

- **Research Questions:** RQ3 (Probabilistic Stockout Early Warning) & RQ6 (Explainable Feature Attribution)
- **Methodology:**
  1. Reconstructs 6 operational risk features (`StockoutFeatureExtractor`) from Ethiopian multi-facility transaction trajectories (`prepare_training_data.build_stockout_features`).
  2. Benchmarks heuristic `RuleBasedStockoutBaseline` against `StockoutClassifierModel` (`RandomForestClassifier`) under strict 80/20 chronological split.
  3. Computes global feature importance (`compute_global_feature_importance`) and local attribution decomposition (`TreeAttributionExplainer`).
- **Outputs:** `metrics.json` & `summary.md`.
