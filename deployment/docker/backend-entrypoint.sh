#!/usr/bin/env sh
set -eu

cd /app/backend

if [ ! -f /app/models/artifacts/stockout/stockout_classifier.joblib ]; then
  echo "[entrypoint] Model artifacts missing in mounted volume; training baseline ML artifacts..."
  python /app/scripts/ml/prepare_training_data.py
  python /app/scripts/ml/train_models.py --module all
fi

echo "[entrypoint] Running Alembic database migrations..."
alembic upgrade head

echo "[entrypoint] Verifying initial RBAC roles and admin bootstrap..."
python -m app.database.bootstrap

echo "[entrypoint] Starting Uvicorn API server on port ${PORT:-8000}..."
exec uvicorn app.main:app \
  --host 0.0.0.0 \
  --port "${PORT:-8000}" \
  --workers "${UVICORN_WORKERS:-2}" \
  --proxy-headers \
  --forwarded-allow-ips="${FORWARDED_ALLOW_IPS:-127.0.0.1,172.16.0.0/12}"
