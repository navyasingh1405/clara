.PHONY: help install db dev api web seed test test-api lint typecheck eval clean

help:
	@echo "Clara — a trustworthy conversational analytics agent"
	@echo ""
	@echo "  make install    Install API and web dependencies"
	@echo "  make db         Start Postgres + pgvector (needs Docker Desktop running)"
	@echo "  make seed       Create schema and generate the deliberately messy seed data"
	@echo "  make seed-local Same, on an embedded Postgres — no Docker needed"
	@echo "  make dev        Run API and web together"
	@echo "  make api        Run the API alone"
	@echo "  make web        Run the web app alone"
	@echo "  make test       Run all tests"
	@echo "  make lint       ruff"
	@echo "  make typecheck  mypy (strict on semantic/ and safety/)"
	@echo "  make eval       Run the eval suite and write a report"

install:
	cd api && uv sync
	cd web && npm install

db:
	docker compose up -d
	@echo "Waiting for Postgres..."
	@docker compose exec -T db sh -c 'until pg_isready -U clara -d clara >/dev/null 2>&1; do sleep 1; done'
	@echo "Postgres ready on localhost:5433"

seed: db
	cd api && uv run python -m clara.scripts.seed

# No Docker? Same PostgreSQL, started in-process. See DECISIONS.md.
db-local:
	cd api && uv sync --extra localdb
	cd api && uv run --extra localdb python -m clara.scripts.localdb

seed-local: db-local
	cd api && uv run --extra localdb python -m clara.scripts.seed

dev:
	@echo "API on :8000, web on :3000"
	cd api && uv run uvicorn clara.main:app --reload --port 8000 & \
	cd web && npm run dev

api:
	cd api && uv run uvicorn clara.main:app --reload --port 8000

web:
	cd web && npm run dev

test: test-api

test-api:
	cd api && uv run pytest -q

lint:
	cd api && uv run ruff check clara tests
	cd api && uv run ruff format --check clara tests

fix:
	cd api && uv run ruff check --fix clara tests
	cd api && uv run ruff format clara tests

typecheck:
	cd api && uv run mypy clara

eval:
	cd api && uv run python -m clara.evals.harness

clean:
	docker compose down -v
