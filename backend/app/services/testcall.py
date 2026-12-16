"""Test calls in the browser: hear and talk to your assistant exactly as a caller would, with no phone company.

The browser plays the phone company's part. Each step runs the real phone-line code (voice.incoming,
voice.respond, voice.intake_answer) and turns the TwiML it returns into simple steps for the browser:
lines to speak (and in which language), then what happens next: listen (speech, or the 2 key for Spanish),
transfer to a number, or hang up. So greetings, office hours, Spanish, handoff questions, transfers and
goodbyes behave exactly like a real call. Test calls are saved under Calls as "Test call", use no phone
minutes, and their questions appear as "Try it" tickets, not as customer conversations.
"""

import secrets
import xml.etree.ElementTree as ET
from urllib.parse import parse_qs, urlparse

from sqlalchemy.orm import Session

from app.db.models import Organization, User, VoiceCall
from app.services import voice, voices

CALLER = "Test call"


class TestCallError(Exception):
    """Safe to show."""


def _lang(el: ET.Element) -> str:
    return "es" if (el.get("language") or "").lower().startswith("es") else "en"


def _line(el: ET.Element) -> dict:
    """One spoken line, with the accent and gender of the business's phone voice for the browser to match."""
    return {"text": (el.text or "").strip(), "lang": _lang(el)} | voices.hint(el.get("voice") or "")


def parse(twiml: str) -> dict:
    """TwiML → {"say": [{"text", "lang"}], "next": {...}}."""
    root = ET.fromstring(twiml)
    say: list[dict] = []
    nxt: dict = {"type": "hangup"}
    fallback: list[dict] = []
    gather = None
    for el in root:
        if el.tag == "Say" and gather is None:
            say.append(_line(el))
        elif el.tag == "Say":  # what a carrier says when nobody answered the Gather
            fallback.append(_line(el))
        elif el.tag == "Gather":
            gather = el
            say += [_line(s) for s in el.findall("Say")]
        elif el.tag == "Dial":
            nxt = {"type": "transfer", "number": (el.text or "").strip()}
        elif el.tag == "Reject":
            nxt = {"type": "rejected"}
        elif el.tag == "Redirect" and gather is not None:
            nxt = {"type": "redirect", "action": (el.text or "").strip()}
    if gather is not None:
        nxt = {
            "type": "listen",
            "action": gather.get("action", ""),
            "lang": _lang(gather),
            "keys": "dtmf" in (gather.get("input") or ""),
            # nothing heard: either the carrier asks again (Redirect), or says goodbye and hangs up
            "silence": nxt["action"] if nxt.get("type") == "redirect" else "",
            "fallback": fallback,
        }
    return {"say": [s for s in say if s["text"]], "next": nxt}


def _call(db: Session, org: Organization, call_id: str) -> VoiceCall:
    call = voice._find_call(db, org, call_id)
    if call is None or call.provider != voice.TEST:
        raise TestCallError("That test call has ended. Start a new one.")
    return call


def start(db: Session, org: Organization, user: User) -> dict:
    call_id = "test-" + secrets.token_urlsafe(12)
    twiml = voice.incoming(db, org, call_id=call_id, caller=f"{CALLER} ({user.name or user.email})"[:100], test=True)
    return {"call_id": call_id} | parse(twiml)


def step(db: Session, org: Organization, call_id: str, action: str, speech: str = "", digits: str = "") -> dict:
    """The caller said something (or pressed a key, or stayed silent): run the same code a carrier would call."""
    call = _call(db, org, call_id)
    url = urlparse(action)
    q = {k: v[0] for k, v in parse_qs(url.query).items()}
    lang = q.get("lang", "")
    speech = (speech or "").strip()[:1000]
    if url.path.endswith(f"/voice/{org.slug}/respond"):
        twiml = voice.respond(db, org, speech, caller=call.caller, call_id=call_id, digits=digits[:1], lang=lang)
    elif url.path.endswith(f"/voice/{org.slug}/intake"):
        twiml = voice.intake_answer(
            db,
            org,
            q.get("t", ""),
            q.get("k", ""),
            q.get("i", ""),
            speech,
            call_id=call_id,
            retry=bool(q.get("r")),
            lang=lang,
        )
    else:
        raise TestCallError("That step doesn't belong to this call.")
    return parse(twiml)


def end(db: Session, org: Organization, call_id: str) -> dict:
    """Hung up (by either side): finish the call like a carrier's "completed" webhook, with a summary."""
    call = _call(db, org, call_id)
    voice.status(db, org, call_id, "completed")
    db.refresh(call)
    return {"id": call.id, "summary": call.summary, "outcome": call.outcome}
