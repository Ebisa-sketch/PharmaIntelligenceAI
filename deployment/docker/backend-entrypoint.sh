#!/usr/bin/env sh
set -eu

cd /app/backend

echo "[entrypoint] Running Alembic database migrations..."
alembic upgrade head

echo "[entrypoint] Verifying initial RBAC roles and admin bootstrap..."
python -m app.database.bootstrap

echo "[entrypoint] Starting Uvicorn API server on port ${PORT:-8000}..."
exec uvicorn app.main:app \
  --host 0.0.0.0 \
  --port "${PORT:-8000}" \
  --workers "${UVICORN_WORKERS:-2}"
