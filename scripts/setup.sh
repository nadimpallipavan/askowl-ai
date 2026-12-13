#!/usr/bin/env bash
# Same as `make setup`, for machines without make.
set -euo pipefail
cd "$(dirname "$0")/../backend"
python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements-dev.txt
[ -f .env ] || cp .env.example .env
echo "Setup done. Run: cd backend && .venv/bin/uvicorn app.main:app --reload --port 8000"
