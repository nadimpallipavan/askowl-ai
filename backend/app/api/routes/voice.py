"""Phone webhooks (Twilio or Telnyx), one line per business: /voice/<slug>/incoming."""

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Current, current
from app.db.models import Organization
from app.db.session import get_db
from app.services import numbers, relay, testcall, voice

router = APIRouter(tags=["voice"])


def _xml(body: str) -> Response:
    return Response(body, media_type="application/xml")


def _org(db: Session, slug: str) -> Organization | None:
    return db.scalar(select(Organization).where(Organization.slug == slug))


async def _params(request: Request) -> dict[str, str]:
    """Carrier fields (CallSid, From, SpeechResult, ...) from a form post, a JSON post or the URL."""
    data: dict = dict(request.query_params)
    try:
        if "json" in request.headers.get("content-type", ""):
            body = await request.json()
            if isinstance(body, dict):
                data.update(body)
        else:
            data.update(await request.form())
    except Exception:  # noqa: BLE001 - a malformed body just means no fields
        pass
    return {k: str(v) for k, v in data.items() if isinstance(v, str | int | float)}


@router.post("/voice/{slug}/incoming")
async def voice_incoming(slug: str, request: Request, db: Session = Depends(get_db)):
    org = _org(db, slug)
    if not org:
        return _xml(voice.unknown_line())
    p = await _params(request)
    return _xml(voice.incoming(db, org, p.get("CallSid", ""), p.get("From", ""), p))


@router.post("/voice/{slug}/screen")
async def voice_screen(slug: str, request: Request, db: Session = Depends(get_db)):
    """The caller's answer to the robot check ("to reach us, press 1")."""
    org = _org(db, slug)
    if not org:
        return _xml(voice.unknown_line())
    p = await _params(request)
    return _xml(voice.screen(db, org, p.get("CallSid", ""), p.get("Digits", "")))


@router.post("/voice/{slug}/respond")
async def voice_respond(slug: str, request: Request, db: Session = Depends(get_db)):
    org = _org(db, slug)
    if not org:
        return _xml(voice.unknown_line())
    p = await _params(request)
    return _xml(
        voice.respond(
            db,
            org,
            p.get("SpeechResult", ""),
            p.get("From", ""),
            p.get("CallSid", ""),
            digits=p.get("Digits", ""),
            lang=p.get("lang", ""),
        )
    )


@router.post("/voice/{slug}/intake")
async def voice_intake(slug: str, request: Request, db: Session = Depends(get_db)):
    """The caller's answer to one of the business's intake questions."""
    org = _org(db, slug)
    if not org:
        return _xml(voice.unknown_line())
    p = await _params(request)
    return _xml(
        voice.intake_answer(
            db,
            org,
            p.get("t", ""),
            p.get("k", ""),
            p.get("i", ""),
            p.get("SpeechResult", ""),
            p.get("CallSid", ""),
            retry=p.get("r") == "1",
            lang=p.get("lang", ""),
        )
    )


@router.websocket("/voice/{slug}/relay")
async def voice_relay(ws: WebSocket, slug: str):
    """Real-time calls: the carrier's Conversation Relay connects here (see services/relay.py)."""
    await relay.run(ws, slug)


@router.post("/voice/{slug}/relay-done")
async def voice_relay_done(slug: str, request: Request, db: Session = Depends(get_db)):
    """The live part of a real-time call ended (handoff, goodbye, or the connection dropped)."""
    org = _org(db, slug)
    if not org:
        return _xml(voice.unknown_line())
    p = await _params(request)
    return _xml(voice.relay_done(db, org, p.get("CallSid", ""), p.get("HandoffData", ""), p.get("CallStatus", "")))


@router.post("/voice/{slug}/status")
async def voice_status(slug: str, request: Request, db: Session = Depends(get_db)):
    org = _org(db, slug)
    if org:
        p = await _params(request)
        voice.status(db, org, p.get("CallSid", ""), p.get("CallStatus", ""), p.get("CallDuration", ""))
    return Response(status_code=204)


@router.get("/api/voice/usage")
def voice_usage(days: int = 30, cur: Current = Depends(current), db: Session = Depends(get_db)):
    u = voice.usage(db, cur.org, max(1, min(days, 90)))
    lines = [n for n in numbers.live(db, cur.org) if n.status == "active"]
    if lines:  # an AskOwl number: calls are part of the plan, so no carrier name or cost price
        u = {k: v for k, v in u.items() if k not in ("provider", "cost_per_minute", "month_cost")}
        u |= {"askowl_numbers": len(lines)}
    return u


# ---------------- test calls in the browser (no phone company) ----------------
class TestStepIn(BaseModel):
    call_id: str = Field(..., max_length=60)
    action: str = Field("", max_length=600)
    speech: str = Field("", max_length=1000)
    digits: str = Field("", max_length=2)
    handoff: str = Field("", max_length=2000)  # real-time mode: what the live connection handed back


class TestEndIn(BaseModel):
    call_id: str = Field(..., max_length=60)


@router.post("/api/voice/test/start")
def test_call_start(cur: Current = Depends(current), db: Session = Depends(get_db)):
    return testcall.start(db, cur.org, cur.user)


@router.post("/api/voice/test/step")
def test_call_step(body: TestStepIn, cur: Current = Depends(current), db: Session = Depends(get_db)):
    try:
        return testcall.step(db, cur.org, body.call_id, body.action, body.speech, body.digits, body.handoff)
    except testcall.TestCallError as e:
        raise HTTPException(400, str(e)) from e


@router.post("/api/voice/test/end")
def test_call_end(body: TestEndIn, cur: Current = Depends(current), db: Session = Depends(get_db)):
    try:
        return testcall.end(db, cur.org, body.call_id)
    except testcall.TestCallError as e:
        raise HTTPException(400, str(e)) from e
