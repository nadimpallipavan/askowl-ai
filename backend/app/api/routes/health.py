from fastapi import APIRouter

from app.core import config
from app.services import email, embeddings, llm

router = APIRouter(tags=["system"])


@router.get("/health")
def health():
    """Liveness probe for load balancers and Docker."""
    return {"ok": True}


@router.get("/api/info")
def info():
    return {
        "brand": config.BRAND_NAME,
        "env": config.APP_ENV,
        "llm": config.LLM_PROVIDER if llm.is_enabled() else "offline",
        "search": "semantic" if embeddings.is_enabled() else "keyword",
        "demo_login": config.SEED_DEMO,
        "email": email.enabled(),
        "demo_business": config.DEMO_BUSINESS,
        "contact_email": config.CONTACT_EMAIL,
    }
