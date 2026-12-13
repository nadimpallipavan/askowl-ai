from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import Current, current
from app.core import config
from app.db.session import get_db
from app.schemas import SettingsUpdate
from app.services import embeddings, llm, voice

router = APIRouter(prefix="/api/settings", tags=["settings"])


def _settings(org) -> dict:
    base = config.PUBLIC_BASE_URL.rstrip("/")
    return {
        "name": org.name,
        "slug": org.slug,
        "greeting": org.greeting or "",
        "default_greeting": voice.default_greeting(org.name),
        "handoff_number": org.handoff_number or "",
        "widget_color": org.widget_color,
        "voice_webhook_url": f"{base}/voice/{org.slug}/incoming",
        "widget_snippet": f'<script src="{base}/widget/widget.js" data-business="{org.slug}" defer></script>',
        "widget_test_page": f"{base}/widget/demo.html?business={org.slug}",
        "ai_mode": config.LLM_PROVIDER if llm.is_enabled() else "offline (reads back best document section)",
        "search_mode": "semantic (embeddings)" if embeddings.is_enabled() else "keyword",
    }


@router.get("")
def get_settings(cur: Current = Depends(current)):
    return _settings(cur.org)


@router.patch("")
def update_settings(body: SettingsUpdate, cur: Current = Depends(current), db: Session = Depends(get_db)):
    optional = {"greeting", "handoff_number"}  # empty string clears these
    for field, value in body.model_dump(exclude_none=True).items():
        value = value.strip()
        setattr(cur.org, field, (value or None) if field in optional else value)
    db.commit()
    return _settings(cur.org)
