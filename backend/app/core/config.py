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
    o.strip()
    for o in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",")
    if o.strip()
]

# Branding - change the startup name here, nothing else needs to change.
BRAND_NAME = os.getenv("BRAND_NAME", "AskOwl AI")

# Which customer's knowledge base to load. Each tenant is a folder in data/tenants/.
TENANT = os.getenv("TENANT", "demo_streaming")
TENANTS_DIR = DATA_DIR / "tenants"

# LLM: "none" (offline, extractive answers), "anthropic" or "openai".
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "none").lower()
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5")
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

# Retrieval: below this similarity score the AI hands off to a human.
CONFIDENCE_THRESHOLD = float(os.getenv("CONFIDENCE_THRESHOLD", "0.08"))
# Share of the question's key words that must appear in the matched section.
MIN_COVERAGE = float(os.getenv("MIN_COVERAGE", "0.6"))
TOP_K = int(os.getenv("TOP_K", "3"))

# Voice: number a human agent answers on when the AI hands off (E.164, e.g. +15615550123).
HUMAN_HANDOFF_NUMBER = os.getenv("HUMAN_HANDOFF_NUMBER", "")

# Storage
DB_PATH = Path(os.getenv("DB_PATH", str(DATA_DIR / "askowl.db")))

# Cost model for the dashboard (edit with the customer's real numbers).
AI_COST_PER_MINUTE = float(os.getenv("AI_COST_PER_MINUTE", "0.08"))  # telephony + speech + LLM
AVG_CALL_MINUTES = float(os.getenv("AVG_CALL_MINUTES", "4"))
HUMAN_HOURLY_COST = float(os.getenv("HUMAN_HOURLY_COST", "22"))  # loaded wage per agent hour
HUMAN_CALLS_PER_HOUR = float(os.getenv("HUMAN_CALLS_PER_HOUR", "5"))


def tenant_dir(tenant: str | None = None) -> Path:
    return TENANTS_DIR / (tenant or TENANT)
