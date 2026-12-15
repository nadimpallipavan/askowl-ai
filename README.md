# AskOwl AI

**An AI receptionist for any business, trained on its own documents.**
A business signs up, uploads its FAQs, price lists and policies, and gets:

- a **chat widget** for its website (one line of code),
- **team logins** with roles (owner, admin, agent), emailed invites, "forgot password" by email and login attempt limits,
- **handoffs the team can act on**: visitor contact details, email alerts, assign, notes and history,
- a **phone line** answered by AI (Telnyx or Twilio), with monthly minute limits and a minutes counter,
- **a developer API** (`/v1`, API keys from the dashboard): answers, tickets, booking, knowledge and calls for a business's own website, app or back office, with a guide at `/developers/` and an OpenAPI spec at `/v1/openapi.json`,
- **plans and billing**: a 14-day free trial (no card), Starter, Growth and Pro monthly or yearly through Stripe Checkout, plan limits (phone minutes, team members, website pages, features), a billing page and Stripe's portal for cards, invoices and cancelling,
- **office hours**: closed-now notices in chat and on calls, holidays, an after-hours number for urgent calls, live answers to "are you open now?", and after-hours tickets tagged,
- **spam call protection**: block and allow lists, a "press 1" check for hidden, unverified (STIR/SHAKEN) or repeat callers, and robocall scripts ended automatically,
- **English and Spanish** in the chat and on the phone ("para español, oprima dos"): free on-server translation (OPUS-MT, ONNX), with every number checked after translating,
- **tickets** for everything the AI couldn't handle, for staff to close,
- **accuracy tests** that prove the AI is right before customers see it,
- **research**: ask a business question, AskOwl reads the pages (or searches the web, with an Anthropic key) and writes a cited report that can be saved to the knowledge base,
- **insights**: what customers ask, what the AI couldn't answer, and a one-click way to fill those gaps,
- an **invoice auditor**: save each vendor's contract once, upload invoices (PDF or text), and get overcharges, duplicates, maths errors and extra charges flagged, with a history of money recovered.

Every business's data is fully separated. Works offline with no API keys; plug in Claude/OpenAI for natural answers and meaning-based search.

![Dashboard](docs/images/dashboard.png)

## Quick start (macOS / Linux)

```bash
make setup
make dev
```
Open http://localhost:8000 for the homepage, or http://localhost:8000/app/ for the dashboard → log in with the demo business `demo@askowl.ai` / `demo1234`, or **Create account** for your own.

- Every command, step by step: **[docs/TERMINAL_GUIDE.md](docs/TERMINAL_GUIDE.md)**
- Going live on your Hostinger VPS (one command): **[docs/DEPLOY_HOSTINGER_VPS.md](docs/DEPLOY_HOSTINGER_VPS.md)**

## Repository layout

```
askowl-ai/
├── backend/                   Python · FastAPI · SQLAlchemy
│   ├── app/
│   │   ├── main.py            app startup (creates tables, seeds demo), serves frontend
│   │   ├── schemas.py         request/response models
│   │   ├── core/              settings, password hashing + login tokens
│   │   ├── db/                database engine + tables (orgs, users, documents, chunks,
│   │   │                      tickets, eval cases/runs)
│   │   ├── api/
│   │   │   ├── deps.py        "who is logged in" for every protected route
│   │   │   └── routes/        auth, documents, assistant, public (widget), tickets,
│   │   │                      evals, settings, voice, invoices, health
│   │   └── services/          business logic: rag, semantic, ingest, documents, embeddings, llm,
│   │                          voice, tickets, evals, orgs, invoice
│   ├── data/tenants/          sample data used to seed the demo business
│   └── tests/                 end-to-end API tests
├── frontend/                  HTML · CSS · JS, no build step
│   ├── index.html             login/sign-up + business dashboard
│   ├── assets/                styles and app code
│   └── widget/                embeddable chat widget + test page
├── docs/                      terminal guide, deployment, architecture, demo script
├── docker-compose.prod.yml    production: app + Postgres + HTTPS (Caddy) on a VPS
├── deploy/                    Caddyfile + production settings template
├── render.yaml                alternative one-click deploy on Render
├── docker-compose.yml         Postgres + app locally
├── Makefile                   every command (`make help`)
└── .github/workflows/ci.yml   lint + tests on every push
```

## API overview (full docs at `/docs` when running locally)

| Area | Endpoints |
|---|---|
| Accounts | `POST /api/auth/signup`, `POST /api/auth/login`, `GET /api/auth/me` |
| Knowledge base | `GET/POST /api/documents`, `DELETE /api/documents/{id}` |
| Assistant | `POST /api/ask` (owner playground) |
| Website widget | `GET /api/public/{slug}/config`, `POST /api/public/{slug}/ask` |
| Team | `GET /api/team`, `POST /api/team/invites`, `PATCH/DELETE /api/team/members/{id}`, `GET/POST /api/invites/{token}[/accept]` |
| Phone (Telnyx or Twilio) | `POST /voice/{slug}/incoming`, `/respond`, `/status` (call ended); `GET /api/voice/usage` |
| Tickets | `GET /api/tickets`, `PATCH /api/tickets/{id}`, `GET /api/stats` |
| Research | `POST /api/research`, `GET /api/research`, `GET/DELETE /api/research/{id}`, `POST /api/research/{id}/save` |
| Insights | `GET /api/analytics?days=30`, `POST /api/documents/quick-answer` |
| Accuracy tests | `GET/POST /api/eval/cases`, `POST /api/eval/run`, `GET /api/eval/latest` |
| Spam calls | `GET /api/spam`, `PUT /api/spam/settings`, `POST/DELETE /api/spam/numbers`, `POST /api/spam/calls/{id}/block` / `not-spam`; phone `POST /voice/{slug}/screen` |
| Office hours | `GET/PUT /api/settings/hours` |
| Developer API (key) | `GET /v1/me`, `POST /v1/answers`, `GET /v1/tickets[/{id}]`, `POST /v1/tickets/{id}/contact`, `GET /v1/services`, `GET /v1/availability`, `GET/POST /v1/appointments`, `DELETE /v1/appointments/{id}`, `GET/POST /v1/knowledge`, `DELETE /v1/knowledge/{id}`, `GET /v1/calls[/{id}]`; keys: `GET /api/developer`, `POST/DELETE /api/developer/keys` |
| Plans and billing | `GET /api/plans` (public), `GET /api/billing`, `POST /api/billing/checkout`, `POST /api/billing/portal`, `POST /api/billing/webhook` (Stripe) |
| Settings | `GET/PATCH /api/settings`, `GET/PUT /api/settings/intake`, `GET/PUT /api/settings/languages` |
| Contracts | `GET/POST /api/contracts`, `PUT/DELETE /api/contracts/{id}`, `POST /api/contracts/sample` |
| Invoice audits | `POST /api/invoice/check`, `POST /api/invoice/upload`, `GET /api/invoice/audits`, `GET/PATCH /api/invoice/audits/{id}` |

## Docs
[Terminal guide](docs/TERMINAL_GUIDE.md) · [Hostinger VPS](docs/DEPLOY_HOSTINGER_VPS.md) · [Other hosting](docs/DEPLOYMENT.md) · [Architecture](docs/ARCHITECTURE.md) · [Demo script](docs/DEMO_SCRIPT.md) · [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md)
