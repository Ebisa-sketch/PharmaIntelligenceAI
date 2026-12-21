# PharmaIntelligenceAI — Deployment Verification Report

This document records the deployment configuration, build/test verification results, and exact Windows PowerShell operational commands for **PharmaIntelligenceAI**.

---

## Findings

### DEP-01: Docker Backend Evaluation Write Permission
- **Finding ID:** DEP-01
- **Severity:** High
- **File and function affected:** `deployment/docker/backend.Dockerfile` (build-time `evaluate_models.py` invocation)
- **Actual evidence:** `evaluate_models.py --strict` previously wrote to `/app/research/results/forecasting/evaluation_summary.json`, which is not owned by non-root `appuser` (who owns `/app/models` and `/app/logs`).
- **Why it matters:** Running strict model verification as `appuser` during image build or startup fails with `PermissionError` if writing outside `/app/models` or `/app/logs`.
- **Recommended correction:** Invoke `evaluate_models.py --output /app/models/artifacts/evaluation_summary.json --strict` in `deployment/docker/backend.Dockerfile`.
- **Test required:** `docker compose build` and `evaluate_models.py --strict`.
- **Verification result:** `docker compose build` (`pharmaintelligenceai-backend`, `pharmaintelligenceai-frontend`), standalone `docker build -f deployment/docker/ml.Dockerfile` (`pharmaintelligence-ml:verify`), and `evaluate_models.py --output /app/models/artifacts/evaluation_summary.json --strict` all exited `0`. Live 5-service Compose startup (`db`, `redis`, `backend`, `frontend`, `nginx`) succeeded with all health checks passing (`alembic current` = `0005_audit_log_immutability (head)`, `redis-cli ping` = `PONG`, `GET /health` & `GET /api/v1/health` = `200` healthy PostgreSQL connected, `GET /login` = `200`). Startup with placeholder `.env` `SECRET_KEY` was also verified to fail closed (`RuntimeError: Production startup blocked`).
- **Status:** COMPLETE

### DEP-02: Local Dev Database Initialization via Alembic
- **Finding ID:** DEP-02
- **Severity:** Medium
- **File and function affected:** `start.bat`
- **Actual evidence:** `start.bat` previously created `pharmaintelligence_dev.db` using `Base.metadata.create_all(bind=engine)`, bypassing Alembic version tracking.
- **Why it matters:** Schema initialization without `alembic_version` diverges from production migrations (`0001`–`0004`).
- **Recommended correction:** Run `alembic.exe upgrade head` followed by `python.exe -m app.database.bootstrap` inside `start.bat`.
- **Test required:** `tests/test_migrations.py::test_alembic_upgrade_and_downgrade` and `tests/services/test_production_readiness.py::test_bootstrap_initial_data_is_idempotent`.
- **Verification result:** Both tests passed in `pytest tests -v` (`126 passed, 0 failed`).
- **Status:** COMPLETE

### DEP-03: Nginx Direct TLS Termination Template
- **Finding ID:** DEP-03
- **Severity:** Medium
- **File and function affected:** `deployment/nginx/tls.conf`, `deployment/README.md`
- **Actual evidence:** `deployment/nginx/default.conf` serves HTTP on port `80` (for local testing or upstream TLS termination). Direct Nginx HTTPS termination lacked a ready-to-use TLS 1.2/1.3 configuration.
- **Why it matters:** Production deployments terminating TLS on Nginx require HTTP->HTTPS 301 redirects, TLS 1.2/1.3, HSTS, and `X-Forwarded-Proto https`.
- **Recommended correction:** Provide `deployment/nginx/tls.conf` and document certificate mounting in `deployment/README.md`.
- **Test required:** Mount valid PEM certificates and verify HTTPS + HSTS headers in target environment.
- **Verification result:** `deployment/nginx/tls.conf` created and documented; live TLS verification requires target domain certificates.
- **Status:** COMPLETE (Template Ready; Certs External)

---

## Executed Verification Summary (Observed Outputs)

1. **ML Pipeline (`scripts/ml/`):**
   - `.\.venv\Scripts\python.exe scripts/ml/prepare_training_data.py` -> `forecasting_features.csv` (`16688` rows), `ethiopian_facility_monthly.csv` (`2719` rows), `stockout_features.csv` (`2719` rows) (`exit 0`).
   - `.\.venv\Scripts\python.exe scripts/ml/train_models.py --module all` -> Forecasting `WAPE=20.4%, RMSE=20.13, MAE=11.22`; Stockout `ROC-AUC=0.965, F1=0.167, Brier=0.017` (`exit 0`).
   - `.\.venv\Scripts\python.exe scripts/ml/evaluate_models.py --strict` -> `RMSE: 20.13 | MAE: 11.22 | WAPE: 20.4% | R2: 0.915`; Stockout `Precision: 12.5% | Recall: 25.0% | F1: 0.167 | ROC-AUC: 0.965 | Brier: 0.017 | Status: PASS` (`exit 0`).
2. **Backend Lint & Tests (`backend/`):**
   - `..\.venv\Scripts\ruff.exe check .` -> `All checks passed!` (`exit 0`).
   - `..\.venv\Scripts\pytest.exe tests -v` -> `126 passed, 7 warnings in 92.58s` (`exit 0`).
3. **Frontend Lint, Type-Check, Tests, & Production Build (`frontend/`):**
   - `pnpm lint` -> `No ESLint warnings or errors` (`exit 0`).
   - `pnpm type-check` -> `tsc --noEmit` (`exit 0`).
   - `pnpm test` -> `tests 9, pass 9, fail 0` (`exit 0`).
   - `$env:NEXT_PUBLIC_APP_ENV="production"; $env:NEXT_PUBLIC_API_URL="/api/v1"; pnpm build` -> `36/36` routes generated (`exit 0`).
4. **Docker Compose Build, Startup & Runtime Verification:**
   - `docker compose config -q` -> `COMPOSE_CONFIG_OK` (`exit 0`).
   - `docker compose build` -> `pharmaintelligenceai-backend` and `pharmaintelligenceai-frontend` built cleanly (`exit 0`).
   - `docker build -f deployment/docker/ml.Dockerfile -t pharmaintelligence-ml:verify .` -> built cleanly (`exit 0`).
   - `docker compose up -d --force-recreate` (with strong runtime `SECRET_KEY` / `INITIAL_ADMIN_PASSWORD` on ports `18000`/`13000`/`18080`) -> `db`, `redis`, `backend`, `frontend` all `healthy`, `nginx` `Up`; `redis-cli ping` = `PONG`; `alembic current` = `0005_audit_log_immutability (head)`; `http://localhost:18080/health`, `http://localhost:18080/api/v1/health`, and `http://localhost:18080/login` all returned `200`.

---

## Windows PowerShell Deployment & Operations Commands

```powershell
# 1. Configure environment variables
Copy-Item deployment/environments/.env.production.example .env
# Edit .env and set strong SECRET_KEY, POSTGRES_PASSWORD, INITIAL_ADMIN_PASSWORD, TRUSTED_PROXIES, BACKEND_CORS_ORIGINS

# 2. Run ML pipeline & strict gate locally (optional pre-check)
.\.venv\Scripts\python.exe scripts/ml/prepare_training_data.py
.\.venv\Scripts\python.exe scripts/ml/train_models.py --module all
.\.venv\Scripts\python.exe scripts/ml/evaluate_models.py --strict

# 3. Run backend & frontend test suites
cd backend; ..\.venv\Scripts\ruff.exe check .; ..\.venv\Scripts\pytest.exe tests -v; cd ..
cd frontend; pnpm lint; pnpm type-check; pnpm test; $env:NEXT_PUBLIC_APP_ENV="production"; $env:NEXT_PUBLIC_API_URL="/api/v1"; pnpm build; cd ..

# 4. Build and start production Docker Compose stack (requires Docker Desktop running)
docker compose build
docker compose up -d

# 5. Check service status and health endpoints
docker compose ps
Invoke-RestMethod http://localhost/health
Invoke-RestMethod http://localhost/api/v1/health

# 6. Run migrations (also executed automatically by backend-entrypoint.sh)
docker compose exec backend alembic upgrade head

# 7. Backup and verify PostgreSQL restore
.\scripts\database\backup_postgres.ps1 -OutputDir backups
.\scripts\database\restore_postgres.ps1 -BackupFile backups\pharmaintelligence_db_YYYYMMDD_HHMMSS.dump -VerifyOnly
```
