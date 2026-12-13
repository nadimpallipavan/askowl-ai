# Backend (FastAPI)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
uvicorn app.main:app --reload --port 8000     # API docs: http://localhost:8000/docs
pytest -q                                     # tests
ruff check app tests                          # lint
```

Structure: `app/api/routes` (HTTP) → `app/services` (logic) → `data/tenants` (customer data).
Settings live in `app/core/config.py` and are read from `.env`.

Add a customer: create `data/tenants/<name>/` with `name.txt`, `kb/*.md`, `eval/testset.json`
and optionally `contracts/*.json`, then set `TENANT=<name>`.
