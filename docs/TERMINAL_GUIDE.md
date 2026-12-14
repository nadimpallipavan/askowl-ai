# Terminal guide (macOS)

Every command you need, in order. Copy one block at a time into Terminal.
Lines starting with `#` are comments — you don't need to type them.

---

## 0. One-time Mac setup (skip what you already have)

```bash
# Check tools
python3 --version      # need 3.10 or newer
git --version
make --version

# If git or make is missing, install Apple's command-line tools:
xcode-select --install
```

> You use Anaconda (you see `(base)` in your prompt). That's fine — the project creates
> its own isolated environment in `backend/.venv`, so it won't touch your conda packages.

---

## 1. Get the project onto your Mac

Download `askowl-ai.zip` from your Google Drive folder **ASKOWL AI** (it lands in Downloads), then:

```bash
mkdir -p ~/Projects
cd ~/Projects
unzip ~/Downloads/askowl-ai.zip
cd askowl-ai
ls
```

You should see: `backend  frontend  docs  scripts  Makefile  README.md  docker-compose.yml`

> Keep code in `~/Projects`, **not** inside the Google Drive sync folder — the `.venv`
> folder has thousands of files and Drive would keep syncing them.

---

## 2. Install (one time)

```bash
make setup
```

This creates `backend/.venv`, installs every package, and creates `backend/.env`.
Takes 1–2 minutes.

---

## 3. Run the app

```bash
make dev
```

Open **http://localhost:8000** for the homepage, and **http://localhost:8000/app/** for the dashboard:
- Log in to the demo business: `demo@askowl.ai` / `demo1234`, or
- Click **Create account** to make your own business and upload your own documents.
Open **http://localhost:8000/docs** → interactive API documentation (try every endpoint).

Stop the server: press `Control + C` in Terminal.

### Run backend and frontend separately (how teams develop)

Terminal tab 1 (`Command + T` opens a new tab):
```bash
cd ~/Projects/askowl-ai
make backend          # API on http://localhost:8000
```
Terminal tab 2:
```bash
cd ~/Projects/askowl-ai
make frontend         # dashboard on http://localhost:5173
```

---

## 4. Everyday commands

| What | Command |
|---|---|
| See every command | `make help` |
| Run the whole app | `make dev` |
| Run tests | `make test` |
| Check code style | `make lint` |
| Auto-fix code style | `make format` |
| AI evaluation report in Terminal | `make eval` |
| Audit the sample invoice in Terminal | `make invoice` |
| Delete local database + caches | `make clean` |
| Port 8000 busy? Use another | `make dev PORT=8001` |

---

## 5. Try the API from Terminal (server must be running)

```bash
# Log in and keep the token
TOKEN=$(curl -s -X POST localhost:8000/api/auth/login -H "Content-Type: application/json" -d '{"email":"demo@askowl.ai","password":"demo1234"}' | python3 -c "import sys,json; print(json.load(sys.stdin)['token'])")

# Ask a question as the business owner
curl -s -X POST localhost:8000/api/ask -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"question": "My TV says no signal"}' | python3 -m json.tool

# Upload a document
curl -s -X POST localhost:8000/api/documents -H "Authorization: Bearer $TOKEN" -F "files=@backend/data/tenants/demo_dental/kb/clinic_faq.md" | python3 -m json.tool

# Ask like a website visitor (no login; uses the business slug)
curl -s -X POST localhost:8000/api/public/streamline-tv-internet-demo/ask -H "Content-Type: application/json" -d '{"question": "What channel is ESPN on?"}' | python3 -m json.tool

# Simulate a phone call (what Telnyx or Twilio sends)
curl -s -X POST localhost:8000/voice/streamline-tv-internet-demo/incoming -d "CallSid=test-1" -d "From=+15615550100"
curl -s -X POST localhost:8000/voice/streamline-tv-internet-demo/respond -d "CallSid=test-1" -d "SpeechResult=my remote won't pair"
curl -s -X POST localhost:8000/voice/streamline-tv-internet-demo/status -d "CallSid=test-1" -d "CallStatus=completed" -d "CallDuration=95"

# Invite a team member (the link is printed once; send it yourself)
curl -s -X POST localhost:8000/api/team/invites -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"email": "sam@example.com", "role": "agent"}' | python3 -m json.tool

# Minutes used this month
curl -s localhost:8000/api/voice/usage -H "Authorization: Bearer $TOKEN" | python3 -m json.tool

# Tickets waiting for staff
curl -s "localhost:8000/api/tickets?status=handoff" -H "Authorization: Bearer $TOKEN" | python3 -m json.tool
```

## 6. Settings (`backend/.env`)

```bash
open -e backend/.env       # opens it in TextEdit
```

| Setting | Example | What it does |
|---|---|---|
| `BRAND_NAME` | `AskOwl AI` | Startup name shown everywhere |
| `PUBLIC_BASE_URL` | `https://xyz.ngrok.app` | Address shown in widget code and phone webhook |
| `LLM_PROVIDER` | `anthropic` | Turn on an AI model for natural answers |
| `ANTHROPIC_API_KEY` | `sk-ant-...` | Your key (never commit it) |
| `HUMAN_HANDOFF_NUMBER` | `+15615550123` | Phone that rings on handoff |

Restart the server after editing (`Control + C`, then `make dev`).


---

## 7. Knowledge base

Log in → **Knowledge base** → drag in PDF, Word, Markdown, text, HTML or CSV files.
Changes apply instantly. Then **Accuracy tests** → **Run all tests**.

Start over with an empty database (deletes all accounts on your Mac):
```bash
make clean
```

## 8. Save your work with Git and GitHub (how companies track code)

One time:
```bash
cd ~/Projects/askowl-ai
git init
git add .
git commit -m "Initial commit: AskOwl AI v0.2"
```

Push to GitHub (create an empty private repo named `askowl-ai` on github.com first):
```bash
git branch -M main
git remote add origin https://github.com/YOUR-USERNAME/askowl-ai.git
git push -u origin main
```

Daily workflow (feature branches, like at an MNC):
```bash
git checkout -b feature/better-voice     # new branch for one change
# ...edit code...
make lint && make test                   # check before committing
git add .
git commit -m "Improve voice greeting"
git push -u origin feature/better-voice  # then open a Pull Request on GitHub
```
GitHub Actions (`.github/workflows/ci.yml`) runs lint + tests on every push automatically.

---

## 9. Phone calls (Telnyx or Twilio)

Pick the phone company in the app under **Website & phone**; the page shows both URLs to paste.
On your live server the URLs already work. To test from your Mac instead:
```bash
brew install ngrok        # needs Homebrew: https://brew.sh
make dev                  # tab 1
ngrok http 8000           # tab 2 → copy the https URL
```
Set `PUBLIC_BASE_URL` in `backend/.env` to the ngrok URL and restart, so the app shows the right address.

**Telnyx (lower cost):** portal.telnyx.com → buy a number → Voice → **TeXML Applications** → create one:
- Voice URL (POST): `https://YOUR-SERVER/voice/<your-business-slug>/incoming`
- Status Callback URL: `https://YOUR-SERVER/voice/<your-business-slug>/status`
- Then assign your number to this application.

**Twilio:** Phone Numbers → your number → **A call comes in** → Webhook (POST) → the `/incoming` URL,
and **Call status changes** → the `/status` URL.

Set **Call limits** on the same page (minutes per month, longest call). Call your number.

---

## 9b. Email team invites automatically (optional)

Without email settings, the Team page shows each invite link for you to send by hand.
To have AskOwl email it, pick one free service:

**Gmail (easiest, about 500 emails a day):**
1. Your Google account → Security → turn on **2-Step Verification**.
2. Open https://myaccount.google.com/apppasswords → create an app password named `AskOwl` → copy the 16 letters.
   (This is not your Gmail password, and you can delete it any time.)

**Brevo (300 a day, better for a real business):** sign up at brevo.com, verify a sender address,
then copy the SMTP login and key from **SMTP & API**.

Put the settings in the server's settings file (never in Git, never in a chat):
```bash
ssh root@187.4.219.240
cd /opt/askowl-ai && nano deploy/.env
```
Add these lines (Gmail example), save with Ctrl+O, Enter, Ctrl+X:
```
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=you@gmail.com
SMTP_PASSWORD=abcdefghijklmnop
SMTP_FROM=you@gmail.com
```
Restart and check:
```bash
bash scripts/update.sh
```
In the app: **Team → Send me a test email**. If it says it can't reach the email service, try
`SMTP_PORT=465` and `SMTP_SECURITY=ssl`, then run `bash scripts/update.sh` again.

## 10. Docker with Postgres (production-style)

Install Docker Desktop, then:
```bash
make docker-up        # app on http://localhost:8000 using a Postgres database
make docker-down
```

## 11. Put it on the internet

See [DEPLOYMENT.md](DEPLOYMENT.md): Render deploys straight from your GitHub repo,
and your Hostinger domain points to it.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `make: command not found` | `xcode-select --install` |
| `Address already in use` | `make dev PORT=8001` or `lsof -ti:8000 \| xargs kill` |
| `No module named ...` | `make setup` again |
| Blank dashboard | Make sure the server is running and open http://localhost:8000 (not the HTML file) |
| Changes not showing | Hard refresh the browser: `Command + Shift + R` |
