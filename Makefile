# Everyday commands. `make help` lists them.
SHELL := /bin/bash
.DEFAULT_GOAL := help

BACKEND  := cd backend &&
FRONTEND := cd frontend &&
PROD     := docker compose -f docker-compose.prod.yml --env-file .env.production

.PHONY: help
help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

# --- setup ---------------------------------------------------------------------------------------
.PHONY: install
install: ## Install backend + frontend dependencies and git hooks
	$(BACKEND) uv sync
	$(FRONTEND) pnpm install
	uvx pre-commit install

# --- local stack (Docker) ------------------------------------------------------------------------
.PHONY: up down logs ps
up: ## Start the whole dev stack (postgres, redis, api, worker, beat, frontend)
	docker compose up --build -d
down: ## Stop the dev stack (data volumes are kept)
	docker compose down
logs: ## Follow logs of all services
	docker compose logs -f --tail=100
ps: ## Show running services
	docker compose ps

# --- running without Docker (needs local postgres + redis) ---------------------------------------
.PHONY: api worker beat web bootstrap-admin
api: ## Run the API with auto-reload
	$(BACKEND) uv run uvicorn app.main:create_app --factory --reload
worker: ## Run a Celery worker on all queues
	$(BACKEND) uv run celery -A app.workers.celery_app worker -Q default,webhooks,outbound,media,bulk,automation,notifications --loglevel=INFO
beat: ## Run the Celery scheduler (only ever ONE)
	$(BACKEND) uv run celery -A app.workers.celery_app beat -s /tmp/celerybeat-schedule
web: ## Run the Next.js dev server
	$(FRONTEND) pnpm dev

bootstrap-admin: ## Create the first platform admin: make bootstrap-admin email=a@b.com name="A B"
	@test -n "$(email)" -a -n "$(name)" || (echo 'usage: make bootstrap-admin email=you@example.com name="Your Name"' && exit 1)
	$(BACKEND) uv run python -m app.cli create-platform-admin --email "$(email)" --name "$(name)"

# --- database ------------------------------------------------------------------------------------
.PHONY: migrate migration migrate-check
migrate: ## Apply all migrations
	$(BACKEND) uv run alembic upgrade head
migration: ## Create a migration: make migration m="add contacts table"
	@test -n "$(m)" || (echo 'usage: make migration m="describe the change"' && exit 1)
	$(BACKEND) uv run alembic revision --autogenerate -m "$(m)"
migrate-check: ## Fail if models and migrations disagree; test downgrade/upgrade
	$(BACKEND) uv run alembic upgrade head && uv run alembic check && uv run alembic downgrade base && uv run alembic upgrade head

# --- quality -------------------------------------------------------------------------------------
.PHONY: lint format typecheck test check api-types
lint: ## Lint everything
	$(BACKEND) uv run ruff check . && uv run ruff format --check . && uv run lint-imports
	$(FRONTEND) pnpm lint && pnpm format:check
format: ## Auto-format everything
	$(BACKEND) uv run ruff check --fix . && uv run ruff format .
	$(FRONTEND) pnpm format
typecheck: ## Static type checks
	$(BACKEND) uv run mypy
	$(FRONTEND) pnpm typecheck
test: ## Run all tests (backend needs postgres + redis)
	$(BACKEND) uv run pytest --cov
	$(FRONTEND) pnpm test
api-types: ## Regenerate frontend API types from the backend OpenAPI schema
	$(BACKEND) uv run python scripts/export_openapi.py ../frontend/openapi.json
	$(FRONTEND) pnpm gen:api && pnpm exec prettier --write src/lib/api/schema.gen.ts
check: lint typecheck test ## Everything CI runs

# --- production (single server) ------------------------------------------------------------------
.PHONY: prod-build prod-migrate prod-up prod-logs backup
prod-build: ## Build production images
	$(PROD) build
prod-migrate: ## Apply migrations in production
	$(PROD) run --rm migrate
prod-up: ## Start/refresh production services
	$(PROD) up -d --remove-orphans
prod-logs: ## Follow production logs
	$(PROD) logs -f --tail=100
backup: ## Back up the self-hosted production database
	deploy/scripts/backup-postgres.sh
