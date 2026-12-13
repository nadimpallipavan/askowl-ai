from fastapi import APIRouter

from app.core import config
from app.services import llm, rag

router = APIRouter(tags=["system"])


@router.get("/health")
def health():
    """Liveness probe for load balancers and Docker."""
    return {"ok": True}


@router.get("/api/info")
def info():
    kb = rag.get_kb()
    return {
        "brand": config.BRAND_NAME,
        "env": config.APP_ENV,
        "tenant": kb.tenant,
        "tenant_name": kb.tenant_name,
        "documents": sorted({c.source for c in kb.chunks}),
        "chunks": len(kb.chunks),
        "llm": config.LLM_PROVIDER if llm.is_enabled() else "offline (extractive)",
        "voice_handoff_number_set": bool(config.HUMAN_HANDOFF_NUMBER),
    }
