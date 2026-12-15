from fastapi import APIRouter

from app.core import config
from app.services import email, embeddings, llm, semantic, translate
from app.version import VERSION

router = APIRouter(tags=["system"])


@router.get("/health")
def health():
    """Liveness probe for load balancers and Docker."""
    return {"ok": True}


@router.get("/api/info")
def info():
    return {
        "brand": config.BRAND_NAME,
        "version": VERSION,
        "env": config.APP_ENV,
        "llm": config.LLM_PROVIDER if llm.is_enabled() else "offline",
        "search": "meaning + keywords"
        if semantic.status() == "on"
        else ("semantic" if embeddings.is_enabled() else "keyword"),
        "meaning_search": semantic.status(),
        "demo_login": config.SEED_DEMO,
        "google_client_id": config.GOOGLE_CLIENT_ID,
        "email": email.enabled(),
        "demo_business": config.DEMO_BUSINESS,
        "contact_email": config.CONTACT_EMAIL,
        "translation": translate.status()["engine"],
        "billing": bool(config.STRIPE_SECRET_KEY),
        "trial_days": config.TRIAL_DAYS,
    }
