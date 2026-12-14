.PHONY: help install-backend install-frontend run-backend run-frontend test-backend test-frontend lint-backend lint-frontend docker-up docker-down

help:
	@echo "PharmaIntelligence AI - Makefile Commands"
	@echo "-----------------------------------------"
	@echo "make install-backend   - Install backend Python dependencies"
	@echo "make install-frontend  - Install frontend pnpm dependencies"
	@echo "make run-backend       - Run FastAPI backend development server"
	@echo "make run-frontend      - Run Next.js frontend development server"
	@echo "make lint-backend      - Run Ruff lint checks"
	@echo "make lint-frontend     - Run Next.js ESLint & TypeScript checks"
	@echo "make test-backend      - Run backend pytest suites"
	@echo "make test-frontend     - Run frontend unit tests"
	@echo "make docker-up         - Build and start Docker Compose services"
	@echo "make docker-down       - Stop Docker Compose services"

install-backend:
	cd backend && pip install -r requirements.txt

install-frontend:
	pnpm --dir frontend install --frozen-lockfile

run-backend:
	cd backend && uvicorn app.main:app --reload --port 8000

run-frontend:
	pnpm --dir frontend dev

lint-backend:
	cd backend && ruff check .

lint-frontend:
	pnpm --dir frontend lint && pnpm --dir frontend type-check

test-backend:
	cd backend && pytest tests -v

test-frontend:
	pnpm --dir frontend test

docker-up:
	docker compose up -d --build

docker-down:
	docker compose down
