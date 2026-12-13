# Architecture

## Request flow

```
Caller ──► Twilio ──► /voice/*  ─┐
                                 ├──► services/rag.py ──► answer or handoff ──► services/tickets.py
Browser ─► frontend ─► /api/ask ─┘          │
                                            ├── knowledge base: data/tenants/<tenant>/kb/*.md
                                            └── services/llm.py (optional Anthropic / OpenAI)

Dashboard ─► /api/eval/run ──► services/evals.py ──► accuracy, made-up answers, cost per call
Dashboard ─► /api/invoice/* ─► services/invoice.py ─► flags vs data/tenants/<tenant>/contracts/
```

## Layers (backend)

| Layer | Folder | Rule |
|---|---|---|
| API | `app/api/routes/` | HTTP only: validate input, call a service, return JSON. No business logic. |
| Schemas | `app/schemas.py` | The contract with the frontend. Change it deliberately. |
| Services | `app/services/` | Business logic. No FastAPI imports, so it's reusable from scripts and tests. |
| Config | `app/core/config.py` | All settings from environment variables. No secrets in code. |
| Data | `data/tenants/` | One folder per customer. Adding a customer needs no code change. |

## Answer-or-handoff rules (`services/rag.py`)

An answer is given only when all hold:
1. The caller didn't ask for a human or sound upset (`wants_human`).
2. Best section similarity ≥ `CONFIDENCE_THRESHOLD`.
3. ≥ `MIN_COVERAGE` (60%) of the question's key words appear in that section.

## Frontend

Plain HTML/CSS/JS with no build step, so anyone can open and edit it.
`assets/js/config.js` decides the API address:
- served by the backend on :8000 → same origin
- served by `make frontend` on :5173 → `http://localhost:8000`
- production → set your API domain

## Scaling path

| Today | Production |
|---|---|
| TF-IDF retrieval | Embeddings + pgvector / Qdrant |
| SQLite tickets | Postgres |
| One tenant per server (`TENANT`) | Tenant from API key / subdomain |
| Twilio `<Say>` voices | Deepgram + ElevenLabs via Twilio Media Streams |
| Static frontend | React/Next.js when the UI grows |
| `uvicorn` | Docker on AWS ECS / Cloud Run behind a load balancer |
