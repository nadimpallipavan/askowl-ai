# Go live on your Hostinger VPS

Everything runs on the VPS you already pay for:

| Part | What runs it | Extra cost |
|---|---|---|
| AskOwl app (API + dashboard + widget) | Docker container | $0 |
| Database | PostgreSQL in Docker, data on the VPS disk | $0 |
| HTTPS certificate | Caddy + Let's Encrypt, auto-renews | $0 |
| Daily backups | `scripts/backup.sh` (cron, keeps 14 days) | $0 |
| Domain | a subdomain of a domain you own, e.g. `askowl.pavannadimpalli.com` | $0 |
| AI answers | Anthropic API, pay per use (optional) | usage only; set a spending limit |
| Phone line | Telnyx (lower cost) or Twilio, pay per use (optional) | usage only |

**Why not Hostinger "Web App"?** That option runs Node.js apps only; AskOwl's backend is Python.
A VPS is a full Linux server, so it runs Python, Postgres and anything else.

---

## Step 1. Point a subdomain at the VPS (5 min)
1. hPanel → **VPS** → your server → copy the **IP address** (e.g. `82.25.x.x`).
2. hPanel → **Domains** → `pavannadimpalli.com` → **DNS / Nameservers** → **Add record**:
   - Type **A** · Name **askowl** · Points to **your VPS IP** · TTL default → **Add record**.
3. Check from your Mac (wait a few minutes if it shows nothing yet):
   ```bash
   dig +short askowl.pavannadimpalli.com
   ```
   It should print your VPS IP.

## Step 2. Log in to the VPS
From your Mac's Terminal (password or SSH key from hPanel → VPS → **SSH access**):
```bash
ssh root@YOUR_VPS_IP
```
(Or use hPanel → VPS → **Browser terminal**.)

## Step 3. Download AskOwl onto the VPS
```bash
apt-get update && apt-get install -y git
git clone https://github.com/nadimpallipavan/askowl-ai.git /opt/askowl-ai
cd /opt/askowl-ai
```
If the repository is **private**, git asks for a username and password: use your GitHub username and a
**token** as the password (GitHub → Settings → Developer settings → Personal access tokens →
Fine-grained → only this repo → Contents: Read-only).

## Step 4. Run the setup script (5–10 min)
```bash
bash scripts/server-setup.sh askowl.pavannadimpalli.com
```
It installs Docker, turns on the firewall (SSH, HTTP, HTTPS only), creates random database and
security passwords in `deploy/.env`, starts Postgres + AskOwl + HTTPS, and schedules daily backups.

Open **https://askowl.pavannadimpalli.com** → **Create account**. You're live.

## Step 5. Turn on real AI answers (optional)
1. Create a key at console.anthropic.com → **API Keys**, and set a monthly **spending limit** in Billing.
2. On the VPS:
   ```bash
   cd /opt/askowl-ai
   nano deploy/.env          # paste the key after ANTHROPIC_API_KEY=   (Ctrl+O, Enter, Ctrl+X to save)
   bash scripts/update.sh
   ```

---

## Everyday operations (on the VPS, in /opt/askowl-ai)
| Task | Command |
|---|---|
| Deploy your latest GitHub code | `bash scripts/update.sh` |
| Is everything running? | `docker compose -f docker-compose.prod.yml --env-file deploy/.env ps` |
| Live logs | `docker compose -f docker-compose.prod.yml --env-file deploy/.env logs -f backend` |
| Back up now | `bash scripts/backup.sh` |
| List backups | `ls -lh backups/` |
| Restart | `docker compose -f docker-compose.prod.yml --env-file deploy/.env restart` |
| Open the database console | `docker compose -f docker-compose.prod.yml --env-file deploy/.env exec db psql -U askowl askowl` |

Your workflow: change code on your Mac → `git push` → on the VPS `bash scripts/update.sh`.

## Keep it safe
- `deploy/.env` holds your passwords and keys. It's never committed to GitHub. Don't share it.
- Backups live on the same VPS. Once a week, copy one to your Mac:
  `scp root@YOUR_VPS_IP:/opt/askowl-ai/backups/askowl-*.sql.gz ~/Downloads/`
  and turn on Hostinger's VPS snapshots/backups if your plan includes them.
- Keep the server updated monthly: `apt-get update && apt-get upgrade -y`.

## Troubleshooting
| Problem | Fix |
|---|---|
| Browser says "not secure" / no HTTPS | DNS not pointing to the VPS yet. Check `dig +short your.domain`, then `docker compose -f docker-compose.prod.yml --env-file deploy/.env restart caddy` |
| Script says port 80/443 busy | Another web server is running (often nginx/apache from a VPS template). Stop it: `systemctl disable --now nginx apache2`, re-run the script |
| Site shows 502 | App still starting or crashed: check the backend logs command above |
| Forgot to point DNS first | Point it, then re-run `bash scripts/server-setup.sh your.domain` (safe, keeps data) |
