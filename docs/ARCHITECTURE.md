# Architecture

## Flow

```
Website visitor ─► widget.js ─► POST /api/public/{slug}/ask ─┐
Phone caller ───► Telnyx/Twilio ► POST /voice/{slug}/respond ───┼─► services/rag.answer(org, question)
Business owner ─► dashboard ─► POST /api/ask (logged in) ────┘        │
                                                                       ├─ index built from THIS org's chunks only
                                                                       ├─ search: embeddings (OpenAI) or TF-IDF keywords
                                                                       ├─ answer: LLM grounded in sections, or best section
                                                                       └─ handoff rules ─► services/tickets.create(org, …)

Owner uploads PDF/Word/MD/TXT/HTML ─► services/ingest (extract + chunk) ─► services/documents
                                     ─► chunks (+ embeddings) stored with org_id, org.kb_version += 1
```

## Multi-tenancy (how businesses stay separate)
- Every row (`documents`, `chunks`, `tickets`, `eval_cases`, `eval_runs`) has `org_id`.
- Logged-in routes get the org from the token (`api/deps.current`) and filter every query by it.
  Requests for another org's IDs return 404.
- Public routes (widget, voice) identify the business by its URL slug and only read that org.
- The search index is cached per org and rebuilt when `kb_version` changes.
- Tests in `tests/test_core.py` check isolation for documents, answers and tickets.

## Layers
| Layer | Folder | Rule |
|---|---|---|
| Routes | `app/api/routes/` | HTTP only: validate, call a service, return JSON |
| Services | `app/services/` | Business logic, no FastAPI imports |
| Data | `app/db/` | Tables and sessions; SQLite locally, Postgres in production |
| Config | `app/core/` | Settings from env; password hashing (PBKDF2) and JWT tokens |

## Answer-or-handoff rules
1. Caller asks for a person or sounds upset → handoff.
2. Semantic mode: similarity ≥ `EMBEDDING_THRESHOLD`.
   Keyword mode: similarity ≥ `CONFIDENCE_THRESHOLD` **and** ≥ `MIN_COVERAGE` of the question's key words in the section.
3. With an LLM: model must answer from the sections or reply `UNKNOWN` → handoff.

## Security
- Passwords: PBKDF2-SHA256, 260k iterations, random salt.
- Sessions: signed JWT (Bearer header, not cookies), expires after `TOKEN_HOURS`.
- App refuses to start in production without a real `SECRET_KEY`.
- Public widget endpoint: per-IP rate limit (`PUBLIC_RATE_LIMIT` per minute).
- Uploads: size limit and file-type allow-list.

## Next upgrades
| Now | Next |
|---|---|
| Tables created at startup | Alembic migrations |
| In-memory rate limit | Redis (needed with several server instances) |
| Embeddings in a JSON column | pgvector index for large knowledge bases |
| One owner login per business | Team members + roles |
| Twilio `<Say>` | Streaming voice (Deepgram + ElevenLabs) |
| Sample contract for invoices | Per-business contracts + LLM extraction |
| — | Stripe billing |
