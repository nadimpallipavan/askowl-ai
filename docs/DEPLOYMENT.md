# Deploying AskOwl AI (going live)

AskOwl's backend is **Python (FastAPI)**. It needs a host that runs a Python server 24/7.

## Recommended if you have a Hostinger VPS: run everything on it
Lowest cost: app, Postgres database, HTTPS and backups on the VPS you already pay for.
Step-by-step: **[DEPLOY_HOSTINGER_VPS.md](DEPLOY_HOSTINGER_VPS.md)** — one command does the setup.

## Alternative: Render (app) + your Hostinger domain

### 1. Deploy on Render (about 10 minutes)
1. Push the latest code to GitHub (`git push`).
2. Go to https://render.com → sign in with GitHub.
3. **New → Blueprint** → choose `nadimpallipavan/askowl-ai` → **Apply**.
   `render.yaml` creates the web service **and** a Postgres database automatically.
4. When asked for environment values:
   - `PUBLIC_BASE_URL` → your Render URL for now, e.g. `https://askowl-ai.onrender.com`
   - `ANTHROPIC_API_KEY` → your key (or leave empty for offline mode)
   - `OPENAI_API_KEY` → optional, enables meaning-based search
5. Wait for "Live", open the URL, click **Create account**.

`SECRET_KEY` is generated automatically. `SEED_DEMO` is off in production, so there is no public demo login.

### 2. Use your own domain from Hostinger
Example: `app.askowlai.com` (or `askowl.pavannadimpalli.com` with a domain you already own).
1. Render → your service → **Settings → Custom Domains → Add** → type the domain.
   Render shows a CNAME target like `askowl-ai.onrender.com`.
2. Hostinger hPanel → **Domains** → your domain → **DNS / Nameservers** → **Add record**:
   - Type `CNAME`, Name `app` (or `askowl`), Target `askowl-ai.onrender.com`, TTL default.
3. Wait 5–30 minutes. Render issues the HTTPS certificate automatically.
4. Update `PUBLIC_BASE_URL` on Render to `https://app.yourdomain.com` and redeploy.

## Why not Hostinger "Web App" or "PHP/HTML"?
Hostinger's Web App option runs **Node.js** apps (Next.js, Express…). The PHP/HTML option runs
PHP. Neither runs a Python server, so the backend can't live there. Your Hostinger plan is still
useful for: the domain, business email, and a marketing website (e.g. a landing page on
WordPress or the AI Builder) that links to the app.

A **Hostinger VPS** *can* run AskOwl (it's a full Linux server) — use Docker:
```bash
git clone https://github.com/nadimpallipavan/askowl-ai.git && cd askowl-ai
cp backend/.env.example backend/.env    # set SECRET_KEY, APP_ENV=production, keys, PUBLIC_BASE_URL
docker compose up -d --build
```
Then put Nginx or Caddy in front for HTTPS. More work than Render; worth it later for cost/control.

## Production checklist
- [ ] `APP_ENV=production` and a long random `SECRET_KEY`
- [ ] Postgres `DATABASE_URL` (Render sets it)
- [ ] `PUBLIC_BASE_URL` = your real https address
- [ ] `SEED_DEMO=false`
- [ ] An LLM key for natural answers; OpenAI key for semantic search
- [ ] Phone (Telnyx TeXML app or Twilio number): calls → `https://YOUR-DOMAIN/voice/<business-slug>/incoming`, status callback → `.../status`
- [ ] Run **Accuracy tests** for each new business before going live
