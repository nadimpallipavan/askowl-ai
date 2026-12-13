# Changelog

## 0.6.0 — 2026-12-13 — Invoice auditing per business
- Each business saves its own vendor contracts (agreed unit prices, optional measured usage).
- Upload invoices as PDF (tables are read) or text (pipe or space-separated columns); the right
  contract is picked from the vendor name, or chosen by hand.
- Item names are matched flexibly ("Origin Shield" = "Origin Shield (monthly)", typos tolerated).
- Flags: price above contract, more than you used, charged twice, maths error, not in contract,
  total doesn't add up. History with status (needs review / disputed / resolved / approved),
  total overcharges found and money recovered.
- Sample invoice PDF with 4 planted problems: docs/samples/Sample vendor invoice - EdgeFast.pdf.

## 0.5.1 — 2026-12-13
- Insights re-checks open knowledge gaps against the current documents. Gaps the documents now
  cover show "Your documents now answer this" with a one-click "Close tickets" button, and no
  longer count as questions to answer. API: `POST /api/tickets/close-question`.

## 0.5.0 — 2026-12-13 — Insights
- New Insights screen: conversations per day (AI vs team), channels, estimated cost saved.
- Knowledge gaps: unanswered questions grouped and ranked; "Answer this" saves the answer to the
  knowledge base, closes the matching open tickets, and the AI uses it immediately.
- Most-used answers: which document sections answer the most questions.
- API: `GET /api/analytics`, `POST /api/documents/quick-answer`.

## 0.4.1 — 2026-12-13 — Better answers from real documents
- PDFs: section titles are detected from font size/bold, so each section is searched separately
  (a 2-page FAQ went from 4 mixed blocks to 15 clean sections).
- Offline answers pick the most relevant sentences of long sections.
- Smarter word matching (approval/approved, wedding/weddings) and filler question words ignored.
- Sample business PDF + 15 test questions in docs/samples (14/15 offline; the miss safely hands off).

## 0.4.0 — 2026-12-13 — Production on a VPS
- `docker-compose.prod.yml`: AskOwl + PostgreSQL + Caddy (automatic HTTPS), auto-restart.
- `scripts/server-setup.sh`: one-command VPS setup (Docker, firewall, random secrets, DNS + port checks, daily backups).
- `scripts/update.sh` (deploy latest code) and `scripts/backup.sh` (14-day Postgres backups).
- Fix: several server processes starting on an empty Postgres could crash creating tables (advisory lock).
- Test suite can run against Postgres (`TEST_DATABASE_URL`); verified 14/14 on PostgreSQL 16.
- Guide: docs/DEPLOY_HOSTINGER_VPS.md.

## 0.3.0 — 2026-12-13 — Real multi-business platform
- Business accounts: sign up, log in (hashed passwords, JWT sessions).
- Database (SQLAlchemy): SQLite locally, Postgres in production. New file `backend/data/askowl.sqlite3`.
- Upload your own documents: PDF, Word, Markdown, text, HTML, CSV.
- Per-business AI search and answers; optional semantic search (OpenAI embeddings).
- Embeddable website chat widget (`frontend/widget/widget.js`) with test page.
- Per-business phone line: `/voice/<slug>/incoming`.
- Tickets staff can close/reopen with notes; open-handoff badge.
- Per-business accuracy tests (add/remove questions, run, history).
- Settings: business name, greeting, transfer number, widget color.
- `render.yaml` one-click deploy; docker-compose with Postgres; deployment guide.
- 13 end-to-end tests, including data isolation between businesses.

## 0.2.0 — 2026-12-13
- Restructured into `backend/` and `frontend/`; Makefile, Docker, CI, docs.

## 0.1.0 — 2026-12-13
- First demo: RAG assistant, Twilio voice, tickets, evals, invoice auditor, dashboard.
