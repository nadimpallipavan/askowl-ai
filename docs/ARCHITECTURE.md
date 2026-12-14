# Architecture

## Flow

```
Website visitor ─► widget.js ─► POST /api/public/{slug}/ask ─┐
Phone caller ───► Telnyx/Twilio ► POST /voice/{slug}/respond ───┼─► services/rag.answer(org, question)
Business owner ─► dashboard ─► POST /api/ask (logged in) ────┘        │
                                                                       ├─ index built from THIS org's chunks only
                                                                       ├─ search: meaning (bge-small) + TF-IDF keywords
                                                                       ├─ check: cross-encoder scores the candidates
                                                                       ├─ answer: LLM grounded in sections, or best section
                                                                       └─ handoff rules ─► services/tickets.create(org, …)

Owner uploads PDF/Word/MD/TXT/HTML ─► services/ingest (extract + chunk) ─► services/documents
                                     ─► chunks (+ meaning vectors) stored with org_id, org.kb_version += 1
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
2. Hybrid mode (default, `services/semantic.py`, runs on the server's processor with ONNX Runtime):
   - candidates = top 4 sections by meaning (BAAI/bge-small-en-v1.5 vectors) + the top keyword section;
   - a cross-encoder (ms-marco-MiniLM-L-6-v2) reads question + section together and scores each;
   - best score ≥ `SEMANTIC_MIN_SCORE` → answer from that section;
   - otherwise the keyword rule below may answer; otherwise → handoff.
   Why a checker: similarity scores alone overlap (some off-topic questions score higher than real
   reworded ones), so a similarity threshold can't separate them; the cross-encoder can.
   Threshold chosen as the lowest with zero wrong answers on 87 questions (`scripts/benchmark_answers.py`).
3. Keyword mode (models off or unavailable): similarity ≥ `CONFIDENCE_THRESHOLD` **and**
   ≥ `MIN_COVERAGE` of the question's key words in the section.
   OpenAI mode (`OPENAI_API_KEY`, models off): similarity ≥ `EMBEDDING_THRESHOLD`.
4. With an LLM: model must answer from the sections or reply `UNKNOWN` → handoff.

Meaning vectors are stored per section as `model|base64 float32` (`chunks.semantic_vec`), calculated
at upload or on first use, and recalculated if the model changes. About 430 MB of memory and
~0.2 s per question per server process.

## Sign in with Google
The page loads Google Identity Services (accounts.google.com/gsi/client) only when GOOGLE_CLIENT_ID is set and
shows Google's button. Google returns a signed ID token to the page, which posts it to /api/auth/google. The
server verifies it with Google's published keys (PyJWT + JWKS, cached): RS256, audience = our client ID,
issuer accounts.google.com, not expired, email_verified. Accounts are matched by Google id (`users.google_sub`),
else by email (then linked). New Google accounts have no usable password until the person chooses one.

## Live chats
`chats` + `chat_messages`. The widget's first question creates a chat and gets a private key (SHA-256 stored;
sent back in the X-Chat-Key header). Status: ai → waiting (after a handoff) → human (a team member joined; the
AI is skipped and messages are just stored) → ai/closed. The widget polls GET /api/public/{slug}/chats/{id}?after=
every 3 s while open (10 s closed); the open chat in the dashboard polls every 2 s; the list refreshes via
/api/pulse. Polling keeps it working across both server processes without a message broker.

## Calls
`call_turns` stores each line of a call (assistant / caller / event, with the ticket of each question). When the
carrier's "call ended" webhook arrives (once; repeats are ignored), `services/calls.finish` sets the outcome and
summary (facts-only, or AI-written with a key) and emits `call.ended`.

## Phone app and push
/app/ has a web app manifest, icons and a service worker (/app/sw.js: offline page, push display, open the
right screen on tap). Web Push (RFC 8030/8291/8292) via pywebpush: the VAPID key is generated once and stored
in `server_keys`; subscriptions in `push_subscriptions` (endpoint host must be a known push service). Sends
run in a small background pool; 404/410 answers remove the subscription. iPhones need iOS 16.4+ and the app
added to the home screen.

## Live dashboard
`GET /api/pulse` returns a few indexed counts/maximums per business (open handoffs, newest ticket, ticket event,
appointment, kb_version). The dashboard polls it every 4 s while visible (30 s in the background) and refreshes
what changed. Polling instead of WebSockets/SSE: works across both server processes with no message broker,
survives restarts and proxies, and costs a few cheap queries per open dashboard.

## Website import (Knowledge base)
`services/site_import.py`: a background job (`site_imports` table; the page polls it) that fetches the start
page, robots.txt and sitemap(s), then walks same-site links breadth-first up to the page limit (at most 4×
the limit in requests). Each HTML page is converted to Markdown-style text by a small HTMLParser that drops
nav/footer/aside/forms/scripts/hidden elements and prefers <main>/<article>; PDFs go through the normal PDF
reader. Pages are stored with `documents.add_text(..., source_url=...)`; a re-run replaces the document with
the same `source_url` (or leaves it if the text is identical). Jobs left "running" past the time limit after
a restart are marked stopped (only old ones, since another server process may be running a recent one).

## Webhooks (Connections page)
`services/webhooks.emit()` is called after tickets and appointments change (handoff.created, handoff.updated,
appointment.booked, appointment.cancelled). It builds the event once and queues one send per subscribed
connection in a background pool, so requests never wait. Each send: https + public-address check (again at
send time), signed body (`X-AskOwl-Signature: t=..,v1=HMAC-SHA256(secret, "t.body")`), no redirects,
10 s timeout, retries after 5 s and 30 s on timeouts/5xx/408/429, result stored (last 50 per connection),
paused after 15 failures in a row. Slack/Discord addresses get `{"text"}`/`{"content"}` messages.
Known limits: retries waiting in memory are lost on restart; a DNS answer could change between the
address check and the connection (a dedicated egress proxy would close that gap at scale).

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
| Vectors in a text column, searched in memory | pgvector index for very large knowledge bases |
| Twilio `<Say>` | Streaming voice (Deepgram + ElevenLabs) |
| Sample contract for invoices | Per-business contracts + LLM extraction |
| — | Stripe billing |
