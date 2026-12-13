# AskOwl AI

**AI operations for every business.** One knowledge base powers a 24/7 AI voice receptionist,
chat support, an invoice auditor, and an evaluation dashboard that proves the AI is accurate.

![Dashboard](docs/images/dashboard.png)

## Quick start (macOS / Linux)

```bash
make setup    # one time: virtualenv + dependencies + .env
make dev      # http://localhost:8000  (API docs: /docs)
```

Full step-by-step commands: **[docs/TERMINAL_GUIDE.md](docs/TERMINAL_GUIDE.md)**

## Repository layout

```
askowl-ai/
├── backend/                      Python · FastAPI
│   ├── app/
│   │   ├── main.py               app factory, CORS, serves frontend in single-server mode
│   │   ├── schemas.py            request/response models (API contract)
│   │   ├── core/config.py        settings from environment / .env
│   │   ├── api/
│   │   │   ├── router.py         registers all routes
│   │   │   └── routes/           one file per feature: health, assistant, tickets,
│   │   │                         evals, invoices, voice
│   │   └── services/             business logic, no HTTP code
│   │       ├── rag.py            retrieval + answering + handoff rules
│   │       ├── llm.py            Anthropic / OpenAI client (optional)
│   │       ├── voice.py          Twilio call flow
│   │       ├── tickets.py        SQLite ticket store
│   │       ├── evals.py          evaluation engine + cost model
│   │       └── invoice.py        invoice parsing + contract checks
│   ├── data/tenants/             one folder per customer (knowledge base, tests, contracts)
│   ├── tests/                    pytest suite
│   ├── requirements.txt          runtime dependencies
│   ├── requirements-dev.txt      + pytest, ruff
│   ├── pyproject.toml            lint + test config
│   ├── .env.example              settings template
│   └── Dockerfile
├── frontend/                     HTML · CSS · JavaScript (no build step)
│   ├── index.html
│   ├── assets/css/styles.css
│   ├── assets/js/config.js       API address per environment
│   ├── assets/js/api.js          REST client + helpers
│   ├── assets/js/app.js          dashboard logic
│   └── Dockerfile                nginx
├── docs/                         architecture, terminal guide, demo script
├── scripts/                      helper scripts
├── .github/workflows/ci.yml      lint + tests on every push
├── docker-compose.yml            backend + frontend containers
├── Makefile                      every command (`make help`)
└── CONTRIBUTING.md               branch, commit and review rules
```

## Features

| Module | Endpoint(s) |
|---|---|
| RAG assistant | `POST /api/ask`, `POST /api/reload` |
| Voice receptionist (Twilio) | `POST /voice/incoming`, `POST /voice/respond` |
| Tickets & stats | `GET /api/tickets`, `GET /api/stats` |
| Evaluation | `POST /api/eval/run`, `GET /api/eval/latest` |
| Invoice audit | `POST /api/invoice/check`, `POST /api/invoice/upload`, `GET /api/invoice/sample` |
| System | `GET /health`, `GET /api/info` |

Interactive docs for all endpoints: http://localhost:8000/docs

## Docs

- [Terminal guide](docs/TERMINAL_GUIDE.md) — every command, step by step
- [Architecture](docs/ARCHITECTURE.md) — how the pieces fit and how to scale them
- [Demo script](docs/DEMO_SCRIPT.md) — 3-minute interview / sales demo
- [Contributing](CONTRIBUTING.md) — branches, commits, code review
- [Changelog](CHANGELOG.md)
