"""Central settings. Everything can be overridden with environment variables or a .env file."""

import os
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # dotenv is optional
    pass

BASE_DIR = Path(__file__).resolve().parents[2]  # .../backend
REPO_DIR = BASE_DIR.parent
FRONTEND_DIR = Path(os.getenv("FRONTEND_DIR", str(REPO_DIR / "frontend")))
DATA_DIR = BASE_DIR / "data"

APP_ENV = os.getenv("APP_ENV", "development")  # development | production
# Comma-separated origins allowed to call the API (the frontend dev server).
CORS_ORIGINS = [
    o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if o.strip()
]

# Branding - change the startup name here, nothing else needs to change.
BRAND_NAME = os.getenv("BRAND_NAME", "AskOwl AI")

# Which customer's knowledge base to load. Each tenant is a folder in data/tenants/.
TENANT = os.getenv("TENANT", "demo_streaming")
TENANTS_DIR = DATA_DIR / "tenants"

# LLM: "none" (offline, extractive answers), "anthropic" or "openai".
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "none").lower()
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
# What one million tokens cost AskOwl (US dollars), for the AI cost in AskOwl HQ. Defaults: Claude Haiku 5.5.
AI_PRICE_INPUT = float(os.getenv("AI_PRICE_INPUT", "0.10"))
AI_PRICE_OUTPUT = float(os.getenv("AI_PRICE_OUTPUT", "0.50"))
# Free trials: the most AskOwl spends on AI for ALL businesses on a trial together each month (US dollars).
# Once reached, trial chats answer straight from documents until the 1st. 0 = no AI during trials.
TRIAL_AI_BUDGET = float(os.getenv("TRIAL_AI_BUDGET", "15"))
SIGNUPS_PER_IP_DAY = int(os.getenv("SIGNUPS_PER_IP_DAY", "3"))  # new accounts from one address a day; 0 = off
SIGNUP_MIN_MS = int(os.getenv("SIGNUP_MIN_MS", "2500"))  # a person takes longer than this to fill in the sign-up form
SIGNUP_VERIFY_EMAIL = os.getenv("SIGNUP_VERIFY_EMAIL", "true").lower() == "true"  # confirm email before going live
SIGNUP_ONE_PER_DOMAIN = os.getenv("SIGNUP_ONE_PER_DOMAIN", "true").lower() == "true"  # one business per company domain
AI_COST_ALERT = float(os.getenv("AI_COST_ALERT", "5"))  # HQ flags a business whose AI costs more this month
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-haiku-5-5")  # fast and low-cost; answers come from documents
# Harder questions (several parts, comparisons, "what if") go to a stronger model; set SMART_ROUTING=false to
# use ANTHROPIC_MODEL for everything. SMART_COST_FACTOR counts its tokens at that many times the normal price.
ANTHROPIC_SMART_MODEL = os.getenv("ANTHROPIC_SMART_MODEL", "claude-sonnet-5-5")
SMART_ROUTING = os.getenv("SMART_ROUTING", "true").lower() == "true"
SMART_COST_FACTOR = float(os.getenv("SMART_COST_FACTOR", "3"))
ANTHROPIC_VERSION = os.getenv("ANTHROPIC_VERSION", "2026-10-21")
LLM_TIMEOUT = float(os.getenv("LLM_TIMEOUT", "12"))  # seconds; a caller is waiting, so fall back quickly
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

# Retrieval: below this similarity score the AI hands off to a human.
CONFIDENCE_THRESHOLD = float(os.getenv("CONFIDENCE_THRESHOLD", "0.08"))
# Share of the question's key words that must appear in the matched section.
MIN_COVERAGE = float(os.getenv("MIN_COVERAGE", "0.6"))
TOP_K = int(os.getenv("TOP_K", "3"))
# Repeated questions reuse their answer for this long (0 turns the answer cache off). See answer_cache.py.
# Connected tools (MCP): local addresses only for testing on your own computer, never in production.
MCP_ALLOW_PRIVATE = os.getenv("MCP_ALLOW_PRIVATE", "false").lower() == "true"
MCP_TIMEOUT = float(os.getenv("MCP_TIMEOUT", "10"))
MCP_MAX_CALLS = int(os.getenv("MCP_MAX_CALLS", "3"))  # tool calls per answer
# Businesses whose information is this size or smaller (characters) get "full knowledge" answers: the AI
# reads everything for every question instead of the 3 sections a search picks. 0 turns it off.
FULL_KB_CHARS = int(os.getenv("FULL_KB_CHARS", "80000"))
ANSWER_CACHE_SECONDS = int(os.getenv("ANSWER_CACHE_SECONDS", "86400"))

# Voice: number a human agent answers on when the AI hands off (E.164, e.g. +15615550123).
HUMAN_HANDOFF_NUMBER = os.getenv("HUMAN_HANDOFF_NUMBER", "")

# Storage. SQLite on your Mac; set DATABASE_URL to Postgres in production
# (e.g. postgresql+psycopg://user:pass@host:5432/askowl).
DB_PATH = Path(os.getenv("DB_PATH", str(DATA_DIR / "askowl.sqlite3")))
DATABASE_URL = os.getenv("DATABASE_URL", "")
if DATABASE_URL.startswith("postgres://"):  # Render/Heroku style URL
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+psycopg://", 1)
elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1)

# Auth. ALWAYS set SECRET_KEY in production (any long random string).
SECRET_KEY = os.getenv("SECRET_KEY") or ("dev-only-change-me-" + "x" * 32)  # empty in .env = dev default
HANDOFF_ALERTS_PER_HOUR = int(os.getenv("HANDOFF_ALERTS_PER_HOUR", "10"))  # per business, protects email limits

# Sign in with Google. Create an OAuth client ID (type "Web application") in Google Cloud Console and add
# your site's address under "Authorized JavaScript origins". Leave empty to hide the Google button.
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()

# Website import: read a business's own site into its knowledge base (see services/site_import.py).
SITE_IMPORT_MAX_PAGES = int(os.getenv("SITE_IMPORT_MAX_PAGES", "50"))  # most pages one import may add
SITE_IMPORT_DELAY_SECONDS = float(os.getenv("SITE_IMPORT_DELAY_SECONDS", "0.3"))  # pause between requests
SITE_IMPORT_TIME_LIMIT_SECONDS = int(os.getenv("SITE_IMPORT_TIME_LIMIT_SECONDS", "300"))
SITE_IMPORTS_PER_HOUR = int(os.getenv("SITE_IMPORTS_PER_HOUR", "6"))  # per business
# Only for local testing: allow http:// to private network addresses. Never true in production.
SITE_IMPORT_ALLOW_PRIVATE = os.getenv("SITE_IMPORT_ALLOW_PRIVATE", "false").lower() == "true"

# Webhooks: AskOwl sends handoffs and bookings to addresses a business adds (Zapier, Make, Slack, a CRM).
WEBHOOKS_PER_BUSINESS = int(os.getenv("WEBHOOKS_PER_BUSINESS", "5"))
WEBHOOK_TIMEOUT_SECONDS = float(os.getenv("WEBHOOK_TIMEOUT_SECONDS", "10"))
WEBHOOK_EVENTS_PER_HOUR = int(os.getenv("WEBHOOK_EVENTS_PER_HOUR", "500"))  # per business
WEBHOOK_DISABLE_AFTER = int(os.getenv("WEBHOOK_DISABLE_AFTER", "15"))  # failed deliveries in a row
# Only for local testing: allow http:// and private network addresses. Never true in production.
WEBHOOK_ALLOW_PRIVATE = os.getenv("WEBHOOK_ALLOW_PRIVATE", "false").lower() == "true"
RESET_MINUTES = int(os.getenv("RESET_MINUTES", "60"))  # "forgot password" links stop working after this
INVITE_DAYS = int(os.getenv("INVITE_DAYS", "7"))  # invite links stop working after this
TOKEN_HOURS = int(os.getenv("TOKEN_HOURS", "72"))

# Uploads
MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "15"))

# Meaning-based search on this server (no API key, no per-question cost). See services/semantic.py.
# "on": a small embedding model finds sections by meaning, and a small checker model (cross-encoder)
# decides whether the best section really answers the question; keyword search stays as a backup.
# Each server process needs about 430 MB of memory for the two models. "off": keyword search only.
SEMANTIC_SEARCH = os.getenv("SEMANTIC_SEARCH", "on").strip().lower()
MODELS_DIR = Path(os.getenv("MODELS_DIR", str(BASE_DIR / "data" / "models")))
# Spanish: translation on this server (OPUS-MT, ONNX). "off" turns it off.
TRANSLATION = os.getenv("TRANSLATION", "on").strip().lower()
TRANSLATION_THREADS = int(os.getenv("TRANSLATION_THREADS", "2"))
SEMANTIC_EMBED_MODEL = os.getenv("SEMANTIC_EMBED_MODEL", "BAAI/bge-small-en-v1.5")
SEMANTIC_RERANK_MODEL = os.getenv("SEMANTIC_RERANK_MODEL", "Xenova/ms-marco-MiniLM-L-6-v2")
# Checker score needed to answer from a section found by meaning. Chosen on 87 test questions as the
# lowest value with zero wrong answers (see scripts/benchmark_answers.py). Higher = more handoffs.
SEMANTIC_MIN_SCORE = float(os.getenv("SEMANTIC_MIN_SCORE", "-4.5"))
SEMANTIC_THREADS = int(os.getenv("SEMANTIC_THREADS", "1"))
# How much the question's own words count when choosing between sections the checker scores alike
# (e.g. "price of a dental cleaning": the Cleaning section, not Teeth whitening). 0 = checker only.
SEMANTIC_KEYWORD_WEIGHT = float(os.getenv("SEMANTIC_KEYWORD_WEIGHT", "4"))

# Embeddings via OpenAI (optional). Used when OPENAI_API_KEY is set and SEMANTIC_SEARCH is off.
EMBEDDINGS_MODEL = os.getenv("EMBEDDINGS_MODEL", "text-embedding-3-small")
EMBEDDING_THRESHOLD = float(os.getenv("EMBEDDING_THRESHOLD", "0.30"))

# Research assistant
RESEARCH_MAX_LINKS = int(os.getenv("RESEARCH_MAX_LINKS", "5"))
RESEARCH_MAX_BYTES = int(os.getenv("RESEARCH_MAX_BYTES", str(3 * 1024 * 1024)))
RESEARCH_MAX_SEARCHES = int(os.getenv("RESEARCH_MAX_SEARCHES", "5"))  # web searches per report ($0.01 each)
# Only for local testing: allow fetching localhost / private network pages. Never in production.
RESEARCH_ALLOW_PRIVATE = os.getenv("RESEARCH_ALLOW_PRIVATE", "false").lower() == "true"

# Public widget: max questions per visitor IP per minute.
PUBLIC_RATE_LIMIT = int(os.getenv("PUBLIC_RATE_LIMIT", "20"))

# Create a demo business + login on first start (demo@askowl.ai / demo1234).
SEED_DEMO = os.getenv("SEED_DEMO", "true").lower() == "true"

# Public base URL of this server (used to show webhook and widget snippets).
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "http://localhost:8000")
# Where the app can reach itself from the inside (used to import this server's own public pages).
INTERNAL_BASE_URL = os.getenv("INTERNAL_BASE_URL", "http://127.0.0.1:8000")


def app_url(hash_route: str = "") -> str:
    """Link into the dashboard (served at /app/), e.g. app_url("tickets")."""
    return f"{PUBLIC_BASE_URL.rstrip('/')}/app/" + (f"#{hash_route}" if hash_route else "")


# Homepage: the business whose chat bubble visitors can try (leave empty for none), and a contact email.
DEMO_BUSINESS = os.getenv("DEMO_BUSINESS", "").strip()
CONTACT_EMAIL = os.getenv("CONTACT_EMAIL", "").strip()

# Plans and billing (Stripe). With no secret key, billing is off and nobody's trial ever ends.
TRIAL_DAYS = int(os.getenv("TRIAL_DAYS", "14"))
STRIPE_SECRET_KEY = os.getenv("STRIPE_SECRET_KEY", "").strip()  # sk_test_... while testing
STRIPE_WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "").strip()  # whsec_...
STRIPE_API = os.getenv("STRIPE_API", "https://api.stripe.com")

# Outgoing email (team invites). Any SMTP service works: Gmail with an app password, Brevo, Resend, ...
# Leave SMTP_HOST empty to turn email off (invite links are then copied and sent by hand).
SMTP_HOST = os.getenv("SMTP_HOST", "").strip()
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
# starttls (port 587) | ssl (port 465) | none (only for a local test mail server)
SMTP_SECURITY = os.getenv("SMTP_SECURITY", "starttls").strip().lower()
SMTP_USER = os.getenv("SMTP_USER", "").strip()
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM = os.getenv("SMTP_FROM", "").strip() or SMTP_USER  # the address people see the email from
SMTP_FROM_NAME = os.getenv("SMTP_FROM_NAME", "").strip() or BRAND_NAME

# Cost model for the dashboard (edit with the customer's real numbers).
# Phone carriers. Estimated all-in cost per minute (line + speech recognition + voice) for the
# minutes counter; check the carriers' pricing pages and adjust.
VOICE_PROVIDERS = ("twilio", "telnyx")
VOICE_COST_PER_MINUTE = {
    "twilio": float(os.getenv("TWILIO_COST_PER_MINUTE", "0.03")),
    "telnyx": float(os.getenv("TELNYX_COST_PER_MINUTE", "0.015")),
}
VOICE_NAME = os.getenv("VOICE_NAME", "Polly.Joanna")  # text-to-speech voice, both carriers
VOICE_NAME_ES = os.getenv("VOICE_NAME_ES", "Polly.Lupe")  # Spanish (US) voice
TELNYX_SPEECH_ENGINE = os.getenv("TELNYX_SPEECH_ENGINE", "Deepgram")  # Google, Telnyx, Deepgram, ...

# AskOwl HQ (/app/#hq): your own view of every business on this server. Comma-separated emails of
# EXISTING AskOwl logins (yours). Only list an address that already has an account, so nobody else can
# sign up with it. Empty = HQ off.
PLATFORM_ADMINS = frozenset(e.strip().lower() for e in os.getenv("PLATFORM_ADMINS", "").split(",") if e.strip())

# Phone numbers businesses get from AskOwl (services/numbers.py). Bought on YOUR Telnyx account with
# TELNYX_API_KEY; leave it empty and businesses connect their own carrier account instead.
TELNYX_API_KEY = os.getenv("TELNYX_API_KEY", "").strip()
TELNYX_API = os.getenv("TELNYX_API", "https://api.telnyx.com/v2")
PHONE_COUNTRIES = tuple(c.strip().upper() for c in os.getenv("PHONE_COUNTRIES", "US,CA").split(",") if c.strip())
PHONE_MAX_MONTHLY_COST = float(os.getenv("PHONE_MAX_MONTHLY_COST", "2.00"))  # skip numbers that cost you more
PHONE_MAX_UPFRONT_COST = float(os.getenv("PHONE_MAX_UPFRONT_COST", "2.00"))
PHONE_ORDERS_PER_DAY = int(os.getenv("PHONE_ORDERS_PER_DAY", "3"))  # per business, stops runaway buying
PHONE_SERVER_MAX = int(os.getenv("PHONE_SERVER_MAX", "50"))  # numbers on your account, all businesses together
# A business whose assistant is paused (trial over, plan cancelled, payment failed) loses its AskOwl numbers
# after this many days, so you don't pay for numbers nobody pays for. Owners are emailed a week before.
PHONE_RELEASE_AFTER_DAYS = int(os.getenv("PHONE_RELEASE_AFTER_DAYS", "30"))
PHONE_RELEASE_WARN_DAYS = int(os.getenv("PHONE_RELEASE_WARN_DAYS", "7"))

AI_COST_PER_MINUTE = float(os.getenv("AI_COST_PER_MINUTE", "0.08"))  # telephony + speech + LLM
AVG_CALL_MINUTES = float(os.getenv("AVG_CALL_MINUTES", "4"))
HUMAN_HOURLY_COST = float(os.getenv("HUMAN_HOURLY_COST", "22"))  # loaded wage per agent hour
HUMAN_CALLS_PER_HOUR = float(os.getenv("HUMAN_CALLS_PER_HOUR", "5"))


def tenant_dir(tenant: str | None = None) -> Path:
    return TENANTS_DIR / (tenant or TENANT)


# WhatsApp, Messenger and Instagram (Meta). One Meta app for the whole server: its secret checks that
# messages really come from Meta, and the verify token is typed into Meta's webhook settings once.
META_APP_SECRET = os.getenv("META_APP_SECRET", "").strip()
META_VERIFY_TOKEN = os.getenv("META_VERIFY_TOKEN", "").strip()
META_GRAPH_URL = os.getenv("META_GRAPH_URL", "https://graph.facebook.com/v21.0").rstrip("/")
