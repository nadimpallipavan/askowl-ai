import json

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import Current, admin, current
from app.core import config
from app.db.session import get_db
from app.schemas import IntakeIn, SettingsUpdate
from app.services import embeddings, intake, llm, semantic, voice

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
        "voice_status_url": f"{base}/voice/{org.slug}/status",
        "voice_provider": org.voice_provider,
        "voice_providers": list(config.VOICE_PROVIDERS),
        "voice_cost_per_minute": config.VOICE_COST_PER_MINUTE,
        "voice_minutes_limit": org.voice_minutes_limit or 0,
        "voice_max_call_minutes": org.voice_max_call_minutes or 0,
        "widget_snippet": f'<script src="{base}/widget/widget.js" data-business="{org.slug}" defer></script>',
        "widget_test_page": f"{base}/widget/demo.html?business={org.slug}",
        "ai_mode": config.LLM_PROVIDER if llm.is_enabled() else "offline (reads back best document section)",
        "search_mode": {
            "on": "meaning + keywords (on this server)",
            "loading": "meaning + keywords (starting up)",
        }.get(semantic.status(), "semantic (embeddings)" if embeddings.is_enabled() else "keyword"),
    }


@router.get("")
def get_settings(cur: Current = Depends(current)):
    return _settings(cur.org)


@router.patch("")
def update_settings(body: SettingsUpdate, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    optional = {"greeting", "handoff_number"}  # empty string clears these
    for field, value in body.model_dump(exclude_none=True).items():
        if isinstance(value, int):
            setattr(cur.org, field, value)
            continue
        value = value.strip()
        setattr(cur.org, field, (value or None) if field in optional else value)
    db.commit()
    return _settings(cur.org)


@router.get("/intake")
def get_intake(cur: Current = Depends(current)):
    return {"questions": intake.questions(cur.org), "max": intake.MAX_QUESTIONS}


@router.put("/intake")
def save_intake(body: IntakeIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    """Questions to ask before a handoff, in the website chat and on the phone."""
    try:
        qs = intake.parse([q.model_dump() for q in body.questions])
    except intake.IntakeError as e:
        raise HTTPException(400, str(e)) from e
    cur.org.intake_questions = json.dumps(qs)
    db.commit()
    return {"questions": qs, "max": intake.MAX_QUESTIONS}
