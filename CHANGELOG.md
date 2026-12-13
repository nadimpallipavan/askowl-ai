# Changelog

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
