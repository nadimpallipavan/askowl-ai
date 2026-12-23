import json

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import Current, admin, current
from app.core import config
from app.core.ratelimit import Limiter
from app.db.session import get_db
from app.schemas import IntakeIn, LanguagesIn, OfficeHoursIn, SettingsUpdate
from app.services import (
    booking,
    embeddings,
    i18n,
    install,
    intake,
    llm,
    logo,
    office,
    semantic,
    site_style,
    translate,
    voice,
    voices,
)

router = APIRouter(prefix="/api/settings", tags=["settings"])
_check_limit = Limiter(30, 3600)  # website checks per business per hour


def _settings(org) -> dict:
    base = config.PUBLIC_BASE_URL.rstrip("/")
    return {
        "name": org.name,
        "slug": org.slug,
        "greeting": org.greeting or "",
        "default_greeting": voice.default_greeting(org.name),
        "handoff_number": org.handoff_number or "",
        "widget_color": org.widget_color,
        "widget_logo_url": logo.url(org),
        "voice_webhook_url": f"{base}/voice/{org.slug}/incoming",
        "voice_status_url": f"{base}/voice/{org.slug}/status",
        "voice_provider": org.voice_provider,
        "voice_style": voices.key(org),
        "voice_realtime": bool(org.voice_realtime),
        "voices": voices.catalog(),
        "voice_providers": list(config.VOICE_PROVIDERS),
        "voice_cost_per_minute": config.VOICE_COST_PER_MINUTE,
        "voice_minutes_limit": org.voice_minutes_limit or 0,
        "voice_max_call_minutes": org.voice_max_call_minutes or 0,
        "widget_snippet": f'<script src="{base}/widget/widget.js" data-business="{org.slug}" defer></script>',
        **install.status(org),
        "widget_test_page": f"{base}/widget/demo.html?business={org.slug}",
        "ai_tone": org.ai_tone or "friendly",
        "any_language": bool(org.any_language),
        "any_language_ready": llm.is_enabled(),  # needs the AI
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
    if body.any_language and not llm.is_enabled():
        raise HTTPException(400, "Answering in any language needs the AI, which isn't set up on this server.")
    for field, value in body.model_dump(exclude_none=True).items():
        if isinstance(value, int):  # numbers and on/off switches
            setattr(cur.org, field, value)
            continue
        value = value.strip()
        setattr(cur.org, field, (value or None) if field in optional else value)
    db.commit()
    return _settings(cur.org)


class InstallCheckIn(BaseModel):
    url: str = Field(..., min_length=4, max_length=300)


@router.post("/install-check")
def install_check(body: InstallCheckIn, cur: Current = Depends(admin)):
    """Is the chat code on the owner's website? (opens the page and looks for it)"""
    if not _check_limit.allow(f"install:{cur.org.id}"):
        raise HTTPException(429, "Please wait a few minutes before checking again.")
    return install.check(cur.org, body.url)


@router.post("/logo")
async def upload_logo(file: UploadFile = File(...), cur: Current = Depends(admin), db: Session = Depends(get_db)):
    """The business's own logo, shown in the chat header on their website."""
    data = await file.read(logo.MAX_BYTES + 1)
    try:
        logo.save(cur.org, data)
    except logo.LogoError as e:
        raise HTTPException(400, str(e)) from e
    db.commit()
    return _settings(cur.org)


class StyleIn(BaseModel):
    url: str = Field(..., min_length=4, max_length=500)


class StyleApplyIn(BaseModel):
    color: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")
    logo_url: str | None = Field(None, max_length=1000)


@router.post("/match-website")
def match_website(body: StyleIn, cur: Current = Depends(admin)):
    """Match my website: the colour and logo AskOwl suggests from the business's homepage (nothing saved)."""
    if not _check_limit.allow(f"style:{cur.org.id}"):
        raise HTTPException(429, "Please wait a few minutes before trying again.")
    try:
        return site_style.suggest(body.url)
    except site_style.StyleError as e:
        raise HTTPException(400, str(e)) from e


@router.post("/match-website/apply")
def apply_website_style(body: StyleApplyIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    if body.color:
        cur.org.widget_color = body.color.lower()
    if body.logo_url:
        try:
            logo.save(cur.org, site_style.fetch_logo(body.logo_url))
        except (site_style.StyleError, logo.LogoError) as e:
            raise HTTPException(400, str(e)) from e
    db.commit()
    return _settings(cur.org)


@router.delete("/logo")
def remove_logo(cur: Current = Depends(admin), db: Session = Depends(get_db)):
    logo.clear(cur.org)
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


def _languages(org) -> dict:
    chosen = [x for x in (org.languages or "en").split(",") if x]
    return {
        "spanish": "es" in chosen,
        "active": i18n.org_languages(org),  # what customers get right now
        "translation": translate.status(),
    }


@router.get("/languages")
def get_languages(cur: Current = Depends(current)):
    return _languages(cur.org)


@router.put("/languages")
def save_languages(body: LanguagesIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    """Answer customers in Spanish too: website chat (by their language or the ES button) and phone (press 2)."""
    if body.spanish and not translate.available():
        raise HTTPException(400, "Spanish needs translation on the server, which isn't installed here.")
    cur.org.languages = "en,es" if body.spanish else "en"
    db.commit()
    out = _languages(cur.org)
    if body.spanish:
        # Translate the business's own texts once now, so the first Spanish customer doesn't wait.
        org = cur.org
        texts = [org.greeting or ""] + [q["label"] for q in intake.questions(org)]
        texts += [o for q in intake.questions(org) for o in q.get("options", [])]
        from app.services import booking

        texts += [s.name for s in booking.services(db, org, active_only=True)]
        out["preview"] = {
            "greeting": org.greeting
            and i18n.business_text(org.greeting, "es")
            or i18n.t("es", "chat_greeting", name=org.name),
            "phone": voice.greeting(org, "es"),
        }
        translate.warm([t for t in texts if t])
    return out


@router.get("/hours")
def get_hours(cur: Current = Depends(current)):
    return office.settings(cur.org)


@router.put("/hours")
def save_hours(body: OfficeHoursIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    """Office hours: when the team is there. Chat and phone tell customers when you're closed."""
    if not booking.valid_timezone(body.timezone):
        raise HTTPException(400, "Choose a time zone from the list, e.g. America/New_York.")
    try:
        rows = booking.clean_hours([h.model_dump() for h in body.hours])
        closed = office.clean_closed([c.model_dump() for c in body.closed])
        number = office.clean_number(body.after_hours_number)
    except (booking.BookingError, office.OfficeError) as e:
        raise HTTPException(400, str(e)) from e
    if body.enabled and not rows:
        raise HTTPException(400, "Tick at least one day you're open, or turn office hours off.")
    org = cur.org
    org.office_hours_enabled, org.timezone = body.enabled, body.timezone
    org.office_hours, org.office_closed = json.dumps(rows), json.dumps(closed)
    org.office_message, org.office_after_hours_number = body.message.strip(), number
    db.commit()
    return office.settings(org)
