# Contributing

## Branches
- `main` is always deployable. Never commit directly to it.
- One branch per change: `feature/<name>`, `fix/<name>`, `docs/<name>`.

## Commits
Short, present tense, say what changed: `Add PDF upload to invoice audit`, `Fix handoff for angry callers`.

## Before you push
```bash
make format
make lint
make test
```
CI runs the same checks on every push and pull request.

## Pull requests
- Describe what changed and how you tested it.
- Add or update a test for any behaviour change.
- If answers change, run `make eval` and paste the accuracy before/after.

## Code rules
- Routes (`app/api/routes/`) stay thin; logic goes in `app/services/`.
- No secrets in code. Use `backend/.env` (never committed).
- New customer = new folder in `backend/data/tenants/`, not new code.
