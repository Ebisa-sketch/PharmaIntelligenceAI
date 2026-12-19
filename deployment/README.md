# PharmaIntelligence AI - Deployment and Infrastructure

This directory contains containerization profiles, reverse-proxy definitions, environment templates, and deployment instructions for production hosting.

## Contents

- **`docker/`**: Multi-stage Dockerfiles (`backend.Dockerfile`, `frontend.Dockerfile`, `ml.Dockerfile`) and `backend-entrypoint.sh` (ensures ML artifacts, runs `alembic upgrade head`, idempotent initial admin/RBAC bootstrap, and Uvicorn with trusted proxy headers).
- **`nginx/`**: Reverse-proxy configuration routing `/api/*` and `/health` to FastAPI (`backend:8000`) with auth rate-limiting and `/` to Next.js (`frontend:3000`).
- **`environments/`**: Production environment template (`.env.production.example`).
- **`monitoring/`**: Prometheus scrape config and alert rules.

## Option 1: Production Deployment with Docker Compose + Nginx

1. Copy the production environment template to the repository root (PowerShell) and set strong credentials:
   ```powershell
   Copy-Item deployment/environments/.env.production.example .env
   ```
   Update at minimum `SECRET_KEY`, `POSTGRES_PASSWORD`, `INITIAL_ADMIN_PASSWORD`, `TRUSTED_PROXIES`, and `BACKEND_CORS_ORIGINS` (non-local CORS origins must use `https://` when `ENVIRONMENT=production`).

2. Build and start PostgreSQL, Redis, FastAPI backend (with automatic migrations + initial admin bootstrap), Next.js standalone frontend, and Nginx reverse proxy:
   ```powershell
   docker compose up -d --build
   ```

3. Verify service health:
   ```powershell
   docker compose ps
   Invoke-RestMethod http://localhost/health
   Invoke-RestMethod http://localhost/api/v1/health
   ```

4. Database backup and restore verification (PowerShell):
   ```powershell
   .\scripts\database\backup_postgres.ps1 -OutputDir backups
   .\scripts\database\restore_postgres.ps1 -BackupFile backups\pharmaintelligence_db_YYYYMMDD_HHMMSS.dump -VerifyOnly
   ```

5. *(Optional)* Seed demonstration facilities, medicines, and sample inventory into the running backend container:
   ```powershell
   docker compose exec backend python /app/scripts/database/seed_database.py
   ```
   *(Note: When `ENVIRONMENT=production`, terminate TLS/HTTPS in front of Nginx—e.g., Caddy, Cloudflare, or Certbot—so `Secure` HttpOnly refresh cookies and `https://` CORS policies operate cleanly. For HTTP-only local/LAN Docker testing, set `ENVIRONMENT=development` in `.env`.)*

## Option 2: Cloud PaaS (Render / Railway + Vercel)

- A starter [`render.yaml`](../render.yaml) blueprint is included at the repository root for Docker-based backend & frontend deployment.
- When deploying the frontend separately (e.g., Vercel or a separate Render service), set `NEXT_PUBLIC_API_URL` at **build time** to your public backend URL (e.g., `https://api.yourdomain.com/api/v1`), set `NEXT_PUBLIC_APP_ENV=production`, and include the frontend origin in the backend `BACKEND_CORS_ORIGINS` env var.
