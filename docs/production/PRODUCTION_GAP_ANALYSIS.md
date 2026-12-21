# PharmaIntelligenceAI — Production Gap Analysis

This document records the engineering gaps identified during the Final Production Hardening Audit of **PharmaIntelligenceAI**, their root causes, code-level corrections, verification evidence, and remaining institutional/production blockers.

---

## Finding Index

| Finding ID | Severity | Area | Status |
|---|---|---|---|
| GAP-01 | High | Docker Non-Root Evaluation Output Path | COMPLETE |
| GAP-02 | Critical | Stockout ML Same-Step Target Leakage | COMPLETE |
| GAP-03 | High | Single-Class Holdout ROC-AUC = 1.0 | COMPLETE |
| GAP-04 | High | Artificial Fallback Consumption Values | COMPLETE |
| GAP-05 | Medium | Explainability Method Terminology (TreeSHAP vs Perturbation) | COMPLETE |
| GAP-06 | High | Non-Atomic Redis Rate Limit Check + Consume | COMPLETE |
| GAP-07 | High | Frontend Session Restoration Without Token Verification | COMPLETE |
| GAP-08 | Medium | Missing Direct Nginx TLS Termination Template | COMPLETE |
| GAP-09 | Medium | Dev Bootstrap Using `Base.metadata.create_all()` | COMPLETE |
| GAP-10 | High | Real-World Ethiopian Hospital Clinical Validation | BLOCKED (External) |

---

## Detailed Findings

### GAP-01: Non-Root Docker Build Evaluation Output Permission
- **Finding ID:** GAP-01
- **Severity:** High
- **File and function affected:** `deployment/docker/backend.Dockerfile` (build-time evaluation step)
- **Actual evidence:** `evaluate_models.py --strict` defaulted `--output` to `/app/research/results/forecasting/evaluation_summary.json`, while the runtime/evaluation user `appuser` only owned `/app/models` and `/app/logs`.
- **Why it matters:** Non-root container builds or strict post-build verification fail with `PermissionError` when writing outside owned directories.
- **Recommended correction:** Pass `--output /app/models/artifacts/evaluation_summary.json --strict` in `deployment/docker/backend.Dockerfile` so `appuser` writes inside its owned artifacts directory.
- **Test required:** `docker compose build` completing without permission errors and `evaluate_models.py --strict` exiting `0`.
- **Verification result:** `evaluate_models.py --strict` exited `0`; Docker Compose full-stack build/startup verification in `DEPLOYMENT_VERIFICATION.md`.
- **Status:** COMPLETE

### GAP-02: Same-Step Target Leakage in Stockout Feature Pipeline
- **Finding ID:** GAP-02
- **Severity:** Critical
- **File and function affected:** `scripts/ml/prepare_training_data.py` -> `build_stockout_features()`, `backend/app/ml/stockout_classifier.py` -> `StockoutRiskClassifier.predict_risk()`
- **Actual evidence:** Previously, features (`dsr_days`, `safety_buffer_ratio`, `dsr_lead_ratio`) and label (`is_stockout`) were computed from the same period `t` post-transaction stock, leaking current-step stockout state into the prediction target. Additionally, `ml_prob >= 0.70` in `predict_risk()` could override high-coverage (`>= 1.5 * lead_time`) inventory into `Critical` (`0.75`).
- **Why it matters:** Same-step leakage inflates offline holdout metrics and fails to evaluate predictive ability ahead of a future stockout. Unbounded `ml_prob` overrides can misclassify well-stocked items.
- **Recommended correction:** Redesign `build_stockout_features()` to pair period `t` pre-outcome features with the **future** `t+1` stockout outcome (`future_stockout`), and align `StockoutRiskClassifier.predict_risk()` calibration strictly with Days of Stock Remaining (DSR) bands.
- **Test required:** Regression test `test_stockout_features_no_same_step_leakage_and_single_class_auc_invalid` + `test_inference_pipeline` + end-to-end training/evaluation.
- **Verification result:** `prepare_training_data.py` generated `2719` rows; `train_models.py --module all` achieved `ROC-AUC=0.965, F1=0.167, Brier=0.017`; `pytest tests -v` passed `126/126`.
- **Status:** COMPLETE

### GAP-03: Single-Class Holdout Reporting ROC-AUC = 1.0
- **Finding ID:** GAP-03
- **Severity:** High
- **File and function affected:** `scripts/ml/train_models.py` -> `train_stockout_model()`, `scripts/ml/evaluate_models.py` -> `evaluate_models()`
- **Actual evidence:** Single-class holdout splits previously returned `roc_auc = 1.0` instead of marking the evaluation invalid.
- **Why it matters:** Undefined ROC-AUC reported as `1.0` creates false confidence and allows broken splits to pass CI/CD release gates.
- **Recommended correction:** Set `roc_auc = None` and `status = "INVALID_SINGLE_CLASS"` when `len(set(y_test)) <= 1`, and make `--strict` exit non-zero whenever `status != "PASS"`.
- **Test required:** Automated test proving single-class holdout produces `roc_auc is None`, `status == "INVALID_SINGLE_CLASS"`, and fails `evaluate_models.py --strict`.
- **Verification result:** `test_stockout_features_no_same_step_leakage_and_single_class_auc_invalid` passed in `pytest tests -v`.
- **Status:** COMPLETE

### GAP-04: Artificial Fallback Consumption Histories
- **Finding ID:** GAP-04
- **Severity:** High
- **File and function affected:** `backend/app/services/forecasting_service.py` -> `_get_historical_monthly_consumption()`, `generate_forecast()`; `backend/app/services/expiry_service.py` -> `evaluate_expiry_risks()`; `backend/app/schemas/forecasting.py`
- **Actual evidence:** Missing/sparse transaction history previously fell back to synthetic `base_amc = 100.0` (with sinusoidal history) in forecasting and `monthly_rate = 15.0` in expiry evaluation.
- **Why it matters:** Fabricating consumption history in a clinical supply-chain decision-support tool misleads pharmacists about demand and expiry risk.
- **Recommended correction:** Remove artificial `100.0` / `15.0` fallbacks; return `0.0` velocity when no consumption exists and surface explicit `data_insufficient: bool` and `data_warning: Optional[str]` fields on `ForecastResponse`, `ExpiryRiskResponse`, and `ModelComparisonResponse`.
- **Test required:** `test_forecasting_and_expiry_flag_insufficient_data` and `test_cold_chain_compatibility_iqr_isolation_forest_quarantine_and_forecast`.
- **Verification result:** Both tests passed in `pytest tests -v` (`126 passed`).
- **Status:** COMPLETE

### GAP-05: Inaccurate TreeSHAP Attribution Labeling
- **Finding ID:** GAP-05
- **Severity:** Medium
- **File and function affected:** `ml/explainability/shap/tree_attribution.py` -> `TreeAttributionExplainer.explain_instance()`, `backend/app/services/experiment_service.py`, `README.md`
- **Actual evidence:** Leave-one-feature-out baseline perturbation attributions were described as `TreeSHAP (Lundberg & Lee)` in docs and experiment descriptions.
- **Why it matters:** Accurate scientific and engineering documentation is mandatory for healthcare AI governance and auditability.
- **Recommended correction:** Document the method accurately as `leave_one_feature_out_baseline_perturbation` in `TreeAttributionExplainer.explain_instance()` and `Baseline-Referenced Perturbation Attribution (TreeAttributionExplainer)` in `experiment_service.py` and `README.md`.
- **Test required:** `test_explainability_reports_perturbation_method`.
- **Verification result:** Passed in `pytest tests -v` (`126 passed`).
- **Status:** COMPLETE

### GAP-06: Non-Atomic Rate Limit Check and Consume Under Concurrency
- **Finding ID:** GAP-06
- **Severity:** High
- **File and function affected:** `backend/app/core/security.py` -> `AuthRateLimiter.check_and_consume()`, `backend/app/main.py` -> HTTP rate-limit middleware
- **Actual evidence:** Checking allowance (`is_allowed`) and recording usage (`record_failure`) in separate Redis round-trips allows concurrent burst requests to exceed `max_attempts` before the counter increments.
- **Why it matters:** Brute-force and credential-stuffing protections can be bypassed under concurrent requests.
- **Recommended correction:** Implement `_REDIS_CHECK_AND_CONSUME_LUA` in `AuthRateLimiter.check_and_consume()` so Redis atomically checks and consumes in one Lua script evaluation, with `_RATE_LOCK` synchronization in non-production and fail-closed `(False, 5)` in production Redis outages.
- **Test required:** `test_atomic_check_and_consume_redis_lua` using `ThreadPoolExecutor(max_workers=10)`.
- **Verification result:** Passed (`allowed_count == 5`, `blocked_count == 7`, production outage returns `(False, 5)`).
- **Status:** COMPLETE

### GAP-07: Frontend Session Restoration Without Server Verification
- **Finding ID:** GAP-07
- **Severity:** High
- **File and function affected:** `frontend/src/context/AuthContext.tsx` -> `AuthProvider` `useEffect`
- **Actual evidence:** Previously, `AuthProvider` could trust `localStorage` user/token state without validating against the backend on mount.
- **Why it matters:** Revoked, expired, or offline-demo tokens persisted in `localStorage` would render authenticated UI routes until an API call failed.
- **Recommended correction:** Validate stored tokens via `authApi.getCurrentUser()` (`GET /api/v1/auth/me`) on mount, reject offline demo tokens in `NEXT_PUBLIC_APP_ENV === 'production'`, and call `removeStoredToken()` on failure.
- **Test required:** `Frontend AuthContext: validates stored session against /auth/me on mount` in `frontend/tests/unit/client_integration.test.mjs`, plus `pnpm lint`, `pnpm type-check`, `pnpm build`.
- **Verification result:** `pnpm lint` (0 errors), `pnpm type-check` (0 errors), `pnpm test` (9/9 passed), `pnpm build` (36/36 routes built) all exited `0`.
- **Status:** COMPLETE

### GAP-08: Nginx Direct TLS Termination Configuration
- **Finding ID:** GAP-08
- **Severity:** Medium
- **File and function affected:** `deployment/nginx/tls.conf` (new), `deployment/README.md`
- **Actual evidence:** `deployment/nginx/default.conf` only listened on port `80` with HSTS commented out for external TLS termination.
- **Why it matters:** Deployments without an external reverse proxy (Caddy/Cloudflare/ALB) need a ready-to-mount TLS 1.2/1.3 Nginx configuration enforcing HTTPS redirects and HSTS.
- **Recommended correction:** Create `deployment/nginx/tls.conf` (port 80 -> 301 HTTPS, port 443 SSL HTTP/2, TLS 1.2/1.3, HSTS, `X-Forwarded-Proto https`) and document certificate mounting in `deployment/README.md`.
- **Test required:** Nginx syntax/config verification and documentation review.
- **Verification result:** `deployment/nginx/tls.conf` and `deployment/README.md` updated and inspected.
- **Status:** COMPLETE

### GAP-09: Local Dev Startup Using `create_all()` Instead of Alembic
- **Finding ID:** GAP-09
- **Severity:** Medium
- **File and function affected:** `start.bat`
- **Actual evidence:** `start.bat` initialized `pharmaintelligence_dev.db` via `Base.metadata.create_all(bind=engine)` instead of Alembic migrations + idempotent bootstrap.
- **Why it matters:** Bypassing Alembic in local initialization causes schema drift from production migrations (`0001`–`0004`).
- **Recommended correction:** Replace `Base.metadata.create_all(bind=engine)` in `start.bat` with `alembic.exe upgrade head` followed by `python.exe -m app.database.bootstrap`.
- **Test required:** `tests/test_migrations.py::test_alembic_upgrade_and_downgrade` and `tests/services/test_production_readiness.py::test_bootstrap_initial_data_is_idempotent`.
- **Verification result:** Both tests passed in `pytest tests -v` (`126 passed`).
- **Status:** COMPLETE

### GAP-10: Prospective Ethiopian Hospital & Institutional Governance Validation
- **Finding ID:** GAP-10
- **Severity:** High
- **File and function affected:** `models/artifacts/*`, `scripts/ml/train_models.py`
- **Actual evidence:** Current models are trained and evaluated on `salesdaily.csv` (external benchmark) and synthetic/reconstructed Ethiopian facility transaction cohorts (`data/synthetic`, `data/raw`), with `clinical_validation_status = "NOT_CLINICALLY_VALIDATED_SYNTHETIC"`.
- **Why it matters:** Healthcare supply-chain AI cannot be represented as clinically validated in Ethiopian public hospitals without real facility data governance, IRB/institutional approval, and prospective validation.
- **Recommended correction:** Obtain Ethiopian Ministry of Health / hospital IRB approval, ingest de-identified real facility LMIS/bin-card history, and re-run calibration and prospective shadow-mode evaluation before clinical rollout.
- **Test required:** Prospective multi-facility backtest and pharmacist shadow-mode agreement study.
- **Verification result:** Blocked pending external institutional data and governance approval.
- **Status:** BLOCKED
