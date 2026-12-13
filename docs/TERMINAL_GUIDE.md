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

Open **http://localhost:8000** in your browser → the dashboard.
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
# Ask a question
curl -s -X POST localhost:8000/api/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "My TV says no signal"}' | python3 -m json.tool

# Ask something off-topic (should hand off to a human)
curl -s -X POST localhost:8000/api/ask \
  -H "Content-Type: application/json" \
  -d '{"question": "What is the weather tomorrow?"}' | python3 -m json.tool

# Recent tickets
curl -s localhost:8000/api/tickets | python3 -m json.tool

# Run the evaluation
curl -s -X POST localhost:8000/api/eval/run | python3 -m json.tool | head -30

# Audit an invoice file
curl -s -X POST localhost:8000/api/invoice/upload \
  -F "file=@backend/data/tenants/demo_streaming/invoices/sample_cdn_invoice.txt" | python3 -m json.tool

# Simulate a phone call (what Twilio sends)
curl -s -X POST localhost:8000/voice/respond -d "SpeechResult=my remote won't pair"
```

---

## 6. Settings (`backend/.env`)

```bash
open -e backend/.env       # opens it in TextEdit
```

| Setting | Example | What it does |
|---|---|---|
| `BRAND_NAME` | `AskOwl AI` | Startup name shown everywhere |
| `TENANT` | `demo_dental` | Which business to load |
| `LLM_PROVIDER` | `anthropic` | Turn on an AI model for natural answers |
| `ANTHROPIC_API_KEY` | `sk-ant-...` | Your key (never commit it) |
| `HUMAN_HANDOFF_NUMBER` | `+15615550123` | Phone that rings on handoff |

Restart the server after editing (`Control + C`, then `make dev`).

Switch to the dental clinic demo without editing the file:
```bash
cd backend && TENANT=demo_dental .venv/bin/uvicorn app.main:app --reload --port 8000
```

---

## 7. Edit the knowledge base

```bash
open backend/data/tenants/demo_streaming/kb/        # opens the folder in Finder
```
Edit any `.md` file, then reload without restarting:
```bash
curl -s -X POST localhost:8000/api/reload | python3 -m json.tool
make eval
```

---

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

## 9. Phone calls with Twilio

```bash
brew install ngrok        # needs Homebrew: https://brew.sh
make dev                  # tab 1
ngrok http 8000           # tab 2 → copy the https URL
```
In Twilio: Phone Numbers → your number → **A call comes in** → Webhook →
`https://YOUR-NGROK-URL/voice/incoming` (HTTP POST). Call your number.

---

## 10. Docker (optional, production-style)

Install Docker Desktop, then:
```bash
make docker-up        # dashboard http://localhost:5173, API http://localhost:8000
make docker-down
```

---

## Troubleshooting

| Problem | Fix |
|---|---|
| `make: command not found` | `xcode-select --install` |
| `Address already in use` | `make dev PORT=8001` or `lsof -ti:8000 \| xargs kill` |
| `No module named ...` | `make setup` again |
| Blank dashboard | Make sure the server is running and open http://localhost:8000 (not the HTML file) |
| Changes not showing | Hard refresh the browser: `Command + Shift + R` |
