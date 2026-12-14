# AskOwl AI – one place for every command.  Run `make help` to list them.
PY      ?= python3
VENV    := backend/.venv
BIN     := $(VENV)/bin
PORT    ?= 8000
FE_PORT ?= 5173

.DEFAULT_GOAL := help
.PHONY: help setup env dev backend frontend test benchmark lint format eval invoice docker-up docker-down clean

help: ## Show all commands
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

setup: ## Create virtualenv and install backend dependencies
	$(PY) -m venv $(VENV)
	$(BIN)/pip install --upgrade pip
	$(BIN)/pip install -r backend/requirements-dev.txt
	@test -f backend/.env || cp backend/.env.example backend/.env
	@echo "\n✅ Setup done. Next: make dev"

env: ## Create backend/.env from the example (won't overwrite)
	@test -f backend/.env && echo "backend/.env already exists" || (cp backend/.env.example backend/.env && echo "Created backend/.env")

dev: ## Run the whole app (API + dashboard) on http://localhost:8000
	cd backend && .venv/bin/uvicorn app.main:app --reload --reload-dir app --port $(PORT)

backend: ## Run only the API (docs at http://localhost:8000/docs)
	cd backend && FRONTEND_DIR=/nonexistent .venv/bin/uvicorn app.main:app --reload --reload-dir app --port $(PORT)

frontend: ## Run only the dashboard on http://localhost:5173 (needs `make backend` in another tab)
	cd frontend && $(PY) -m http.server $(FE_PORT)

test: ## Run the test suite
	cd backend && .venv/bin/pytest -q

benchmark: ## Measure answer quality: keyword vs meaning search (downloads ~150 MB of models once)
	cd backend && .venv/bin/python ../scripts/benchmark_answers.py

lint: ## Check code style
	cd backend && .venv/bin/ruff check app tests

format: ## Auto-fix code style
	cd backend && .venv/bin/ruff check --fix app tests && .venv/bin/ruff format app tests

eval: ## Run the demo business accuracy tests from the command line
	cd backend && .venv/bin/python -c "from app.db.session import init_db, SessionLocal; from app.db.models import Organization; from app.services import evals, orgs; init_db(); db = SessionLocal(); orgs.seed_demo(db); org = db.query(Organization).filter_by(slug='streamline-tv-internet-demo').first(); r = evals.run(db, org); print({k: v for k, v in r.items() if k != 'rows'})"

invoice: ## Audit the sample invoice from the command line
	cd backend && .venv/bin/python -c "import json; from app.core import config; from app.services import invoice; t = (config.tenant_dir() / 'invoices' / 'sample_cdn_invoice.txt').read_text(); print(json.dumps(invoice.audit(t), indent=2))"

docker-up: ## Run the app with Postgres in Docker
	docker compose up --build

docker-down: ## Stop Docker containers
	docker compose down

clean: ## Remove caches, local database and eval results
	find . -name __pycache__ -prune -exec rm -rf {} + ; rm -rf backend/.pytest_cache backend/.ruff_cache
	rm -f backend/data/*.db backend/data/*.sqlite3 backend/data/eval_results_*.json
