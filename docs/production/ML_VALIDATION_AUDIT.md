# PharmaIntelligenceAI — ML Validation & Explainability Audit

This document audits the machine learning training pipelines, evaluation methodology, artifact provenance, missing-data handling, and explainability claims in **PharmaIntelligenceAI**.

> **Important Governance Notice:** All models in this repository are trained on external benchmark data (`salesdaily.csv`) and synthetic/reconstructed Ethiopian facility transaction cohorts. They are **NOT clinically validated** for autonomous clinical or pharmaceutical decisions and require human pharmacist review.

---

## Findings

### ML-01: Stockout Classifier Same-Step Target Leakage
- **Finding ID:** ML-01
- **Severity:** Critical
- **File and function affected:** `scripts/ml/prepare_training_data.py` -> `build_stockout_features()`; `backend/app/ml/stockout_classifier.py` -> `StockoutRiskClassifier.predict_risk()`
- **Actual evidence:** Previously, features (`dsr_days`, `safety_buffer_ratio`, `dsr_lead_ratio`) and label (`is_stockout`) were derived from the same period `t` post-transaction stock.
- **Why it matters:** Same-step target leakage produces misleadingly optimistic offline scores and does not test forward-looking stockout prediction.
- **Recommended correction:** Pair period `t` features with the **future** `t+1` stockout outcome (`future_stockout = int(bool(next_snap["current_stockout_event"]) or float(next_snap["post_tx_stock"]) <= safety_stock)`) and update `split_protocol` metadata to `"80/20 Chronological Split (Future t+1 Stockout Horizon)"`. Ensure `predict_risk()` calibration respects DSR bands monotonically.
- **Test required:** `test_stockout_features_no_same_step_leakage_and_single_class_auc_invalid`, `test_inference_pipeline`, and `train_models.py --module all` + `evaluate_models.py --strict`.
- **Verification result:**
  - `prepare_training_data.py`: `forecasting_features.csv` `16688` rows; `stockout_features.csv` `2719` rows.
  - `train_models.py --module all`: Forecasting `WAPE=20.4%, RMSE=20.13, MAE=11.22`; Stockout `ROC-AUC=0.965, F1=0.167, Brier=0.017`.
  - `evaluate_models.py --strict`: Forecasting `RMSE: 20.13 | MAE: 11.22 | WAPE: 20.4% | R2: 0.915`; Stockout `Precision: 12.5% | Recall: 25.0% | F1: 0.167 | ROC-AUC: 0.965 | Brier: 0.017 | Status: PASS`.
- **Status:** COMPLETE

### ML-02: Single-Class Holdout Reporting ROC-AUC = 1.0
- **Finding ID:** ML-02
- **Severity:** High
- **File and function affected:** `scripts/ml/train_models.py` -> `train_stockout_model()`; `scripts/ml/evaluate_models.py` -> `evaluate_models()`
- **Actual evidence:** Previously, a holdout split containing only one class defaulted `roc_auc` to `1.0`.
- **Why it matters:** Undefined ROC-AUC masked degenerate splits and allowed strict evaluation gates to pass erroneously.
- **Recommended correction:** Return `roc_auc = None` and `status = "INVALID_SINGLE_CLASS"` when `len(set(y_test)) <= 1`, and fail `evaluate_models.py --strict` with non-zero exit code when `status != "PASS"`.
- **Test required:** `test_stockout_features_no_same_step_leakage_and_single_class_auc_invalid`.
- **Verification result:** Passed in `pytest tests -v` (`roc_auc is None`, `status == "INVALID_SINGLE_CLASS"`, subprocess `--strict` exited non-zero).
- **Status:** COMPLETE

### ML-03: Artificial Fallback Consumption Values in Forecasting & Expiry
- **Finding ID:** ML-03
- **Severity:** High
- **File and function affected:** `backend/app/services/forecasting_service.py` -> `_get_historical_monthly_consumption()`, `generate_forecast()`; `backend/app/services/expiry_service.py` -> `evaluate_expiry_risks()`; `backend/app/schemas/forecasting.py`
- **Actual evidence:** When transaction history was absent or sparse, forecasting previously generated a synthetic `100.0` sinusoidal series and expiry defaulted to `15.0` units/month.
- **Why it matters:** Fabricated consumption histories can cause over-ordering, missed expiry warnings, or unsafe redistribution recommendations.
- **Recommended correction:** Eliminate synthetic `100.0` and `15.0` defaults; return `0.0` consumption when no history exists and populate `data_insufficient=True` with an explicit `data_warning` message on API responses.
- **Test required:** `test_forecasting_and_expiry_flag_insufficient_data` and `test_stockout_flags_data_insufficient_when_velocity_missing`.
- **Verification result:** Both tests passed in `pytest tests -v`.
- **Status:** COMPLETE

### ML-04: Explainability Method Labeling (Perturbation vs TreeSHAP)
- **Finding ID:** ML-04
- **Severity:** Medium
- **File and function affected:** `ml/explainability/shap/tree_attribution.py` -> `TreeAttributionExplainer.explain_instance()`, `backend/app/services/experiment_service.py`, `README.md`
- **Actual evidence:** `TreeAttributionExplainer` computes baseline-referenced leave-one-feature-out perturbations normalized to the output delta, which was previously labeled as `TreeSHAP (Lundberg & Lee)`.
- **Why it matters:** Misstating the attribution algorithm violates scientific transparency and model documentation standards.
- **Recommended correction:** Report `"method": "leave_one_feature_out_baseline_perturbation"` in `TreeAttributionExplainer.explain_instance()` and `"Baseline-Referenced Perturbation Attribution (TreeAttributionExplainer)"` in `experiment_service.py` and `README.md`.
- **Test required:** `test_explainability_reports_perturbation_method`.
- **Verification result:** Passed in `pytest tests -v`.
- **Status:** COMPLETE

### ML-05: Real-World Ethiopian Hospital Clinical Validation
- **Finding ID:** ML-05
- **Severity:** High
- **File and function affected:** `models/artifacts/*/stockout_metadata.json`, `models/artifacts/*/forecasting_metadata.json`
- **Actual evidence:** Artifact metadata explicitly records `clinical_validation_status: "NOT_CLINICALLY_VALIDATED_SYNTHETIC"` and `advisory_notice` requiring prospective Ethiopian hospital validation and pharmacist approval.
- **Why it matters:** Synthetic/cohort metrics (such as `ROC-AUC=0.965` on `2,719` synthetic/reconstructed facility-month rows with `F1=0.167` under class imbalance) do not establish real-world clinical performance.
- **Recommended correction:** Conduct prospective validation with real Ethiopian facility LMIS data under institutional governance before clinical deployment.
- **Test required:** External prospective validation study.
- **Verification result:** Blocked pending real institutional data and clinical governance approval.
- **Status:** BLOCKED
