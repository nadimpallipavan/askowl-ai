"""Voice receptionist, one phone line per business, on Twilio or Telnyx.

Both carriers speak the same XML ("TwiML" on Twilio, "TeXML" on Telnyx), so one code path serves
both. Point the number (Twilio) or TeXML application (Telnyx) at:
    https://YOUR-SERVER/voice/<business-slug>/incoming     (calls)
    https://YOUR-SERVER/voice/<business-slug>/status       (call ended -> minutes counter)
The carrier turns speech into text and our replies into speech.

Costs stay predictable with two limits per business: minutes per calendar month and minutes per
call. Calls are timed by the carrier's "call ended" webhook.
"""

import math
import re
from datetime import UTC, datetime, timedelta
from xml.sax.saxutils import escape, quoteattr

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import config
from app.db.models import CallTurn, Organization, VoiceCall
from app.services import calls, rag, tickets

# After "Anything else?", a reply made only of these words ends the call ("thanks, goodbye", "no that's all").
# Any other word ("no signal on my TV") means it's a real question.
_CLOSING_WORDS = {
    "no",
    "nope",
    "nah",
    "that's",
    "thats",
    "that",
    "is",
    "it",
    "all",
    "nothing",
    "else",
    "goodbye",
    "bye",
    "thanks",
    "thank",
    "you",
    "very",
    "so",
    "much",
    "i'm",
    "im",
    "i",
    "am",
    "good",
    "fine",
    "ok",
    "okay",
    "great",
    "perfect",
    "cool",
    "alright",
    "awesome",
    "have",
    "a",
    "nice",
    "day",
    "cheers",
    "done",
    "we're",
    "were",
    "for",
    "now",
    "yes",
}
_CLOSING_MUST = {"no", "nope", "nah", "nothing", "goodbye", "bye", "thanks", "thank", "cheers", "done", "all", "good"}


def is_goodbye(speech: str) -> bool:
    words = re.findall(r"[a-z']+", speech.lower().replace("’", "'"))
    return bool(words) and len(words) <= 12 and set(words) <= _CLOSING_WORDS and bool(set(words) & _CLOSING_MUST)


_ENDED = {"completed", "busy", "no-answer", "canceled", "failed"}
_OPEN_CALL_CAP_SECONDS = 60 * 60  # a call whose "ended" webhook never arrives counts at most an hour


def _now() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------- XML helpers


def _twiml(body: str) -> str:
    return f'<?xml version="1.0" encoding="UTF-8"?><Response>{body}</Response>'


def _say(text: str) -> str:
    return f"<Say voice={quoteattr(config.VOICE_NAME)}>{escape(text)}</Say>"


def _gather(org: Organization, prompt: str) -> str:
    action = f"{config.PUBLIC_BASE_URL.rstrip('/')}/voice/{org.slug}/respond"
    extra = ""
    if org.voice_provider == "telnyx":
        extra = f" transcriptionEngine={quoteattr(config.TELNYX_SPEECH_ENGINE)}"
    return (
        f'<Gather input="speech" action={quoteattr(action)} method="POST" '
        f'speechTimeout="auto" language="en-US"{extra}>{_say(prompt)}</Gather>'
        + _say("I didn't hear anything. Please call back any time. Goodbye.")
    )


def _transfer_or_hang_up(org: Organization, message: str) -> str:
    if org.handoff_number:
        return _twiml(_say(message) + f"<Dial>{escape(org.handoff_number)}</Dial>")
    return _twiml(_say(message + " Please call back later. Goodbye.") + "<Hangup/>")


def default_greeting(name: str) -> str:
    return f"Hi, thanks for calling {name}. I'm the virtual assistant. How can I help you today?"


def greeting(org: Organization) -> str:
    return org.greeting or default_greeting(org.name)


# ---------------------------------------------------------------- minutes counter


def _month_start(now: datetime) -> datetime:
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _seconds(call: VoiceCall, now: datetime) -> int:
    """Billable seconds. A call still in progress (or whose "ended" webhook never came) counts
    the time so far, capped so a lost webhook can't inflate the total forever."""
    if call.status != "in_progress":
        return call.duration_seconds
    return max(0, min(int((now - call.started_at).total_seconds()), _OPEN_CALL_CAP_SECONDS))


def _billed_minutes(seconds: int) -> int:
    return math.ceil(seconds / 60) if seconds > 0 else 0  # carriers round each call up to the minute


def minutes_this_month(db: Session, org: Organization, now: datetime | None = None) -> int:
    now = now or _now()
    calls = db.scalars(
        select(VoiceCall).where(VoiceCall.org_id == org.id, VoiceCall.started_at >= _month_start(now))
    ).all()
    return sum(_billed_minutes(_seconds(c, now)) for c in calls)


def _find_call(db: Session, org: Organization, call_id: str) -> VoiceCall | None:
    if not call_id:
        return None
    return db.scalar(select(VoiceCall).where(VoiceCall.org_id == org.id, VoiceCall.call_id == call_id))


def usage(db: Session, org: Organization, days: int = 30) -> dict:
    now = _now()
    month = db.scalars(
        select(VoiceCall).where(VoiceCall.org_id == org.id, VoiceCall.started_at >= _month_start(now))
    ).all()
    answered = [c for c in month if c.status != "blocked"]
    minutes = sum(_billed_minutes(_seconds(c, now)) for c in month)
    rate = config.VOICE_COST_PER_MINUTE.get(org.voice_provider, 0.0)
    limit = org.voice_minutes_limit or 0

    start = (now - timedelta(days=days - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    recent = db.scalars(select(VoiceCall).where(VoiceCall.org_id == org.id, VoiceCall.started_at >= start)).all()
    by_day = {(start + timedelta(days=i)).date().isoformat(): 0 for i in range(days)}
    for c in recent:
        key = c.started_at.date().isoformat()
        if key in by_day:
            by_day[key] += _billed_minutes(_seconds(c, now))

    latest = db.scalars(
        select(VoiceCall).where(VoiceCall.org_id == org.id).order_by(VoiceCall.started_at.desc()).limit(20)
    ).all()
    return {
        "provider": org.voice_provider,
        "cost_per_minute": rate,
        "month_minutes": minutes,
        "month_calls": len(answered),
        "month_blocked": len(month) - len(answered),
        "month_cost": round(minutes * rate, 2),
        "avg_call_minutes": round(minutes / len(answered), 1) if answered else 0,
        "minutes_limit": limit,
        "minutes_left": max(0, limit - minutes) if limit else None,
        "max_call_minutes": org.voice_max_call_minutes or 0,
        "series": [{"date": d, "minutes": m} for d, m in by_day.items()],
        "calls": [
            {
                "id": c.id,
                "started_at": c.started_at.isoformat(),
                "caller": c.caller,
                "minutes": _billed_minutes(_seconds(c, now)),
                "seconds": _seconds(c, now),
                "questions": c.turns,
                "status": c.status,
                "provider": c.provider,
            }
            for c in latest
        ],
    }


# ---------------------------------------------------------------- call flow


def incoming(db: Session, org: Organization, call_id: str = "", caller: str = "") -> str:
    limit = org.voice_minutes_limit or 0
    over = limit and minutes_this_month(db, org) >= limit
    if call_id and not _find_call(db, org, call_id):
        db.add(
            VoiceCall(
                org_id=org.id,
                call_id=call_id[:120],
                provider=org.voice_provider,
                caller=caller[:100],
                status="blocked" if over else "in_progress",
            )
        )
        db.commit()
    call = _find_call(db, org, call_id) if call_id else None
    if over:
        msg = f"Thanks for calling {org.name}. Our assistant is not available right now."
        _log(db, call, "event", "This month's phone minutes were used up, so the assistant didn't answer.")
        _log_end(db, org, call, msg)
        return _transfer_or_hang_up(org, msg)
    if call and not _has_turns(db, call):
        _log(db, call, "assistant", greeting(org))
    return _twiml(_gather(org, greeting(org)))


def _log(db: Session, call: VoiceCall | None, speaker: str, text: str, ticket_id=None) -> None:
    """Add a line to the call's transcript."""
    if call is None:
        return
    db.add(CallTurn(call_pk=call.id, org_id=call.org_id, speaker=speaker, text=text[:4000], ticket_id=ticket_id))
    db.commit()


def _has_turns(db: Session, call: VoiceCall) -> bool:
    return db.query(CallTurn.id).filter(CallTurn.call_pk == call.id).first() is not None


def _log_end(db: Session, org: Organization, call: VoiceCall | None, said: str) -> None:
    """What the assistant says when handing over or hanging up, plus a note if it transferred the call."""
    if call is None:
        return
    _log(db, call, "assistant", said)
    if org.handoff_number:
        _log(db, call, "event", f"Transferred to {org.handoff_number}.")


def respond(db: Session, org: Organization, speech: str, caller: str = "", call_id: str = "") -> str:
    call = _find_call(db, org, call_id)
    if call and org.voice_max_call_minutes:
        if _now() - call.started_at > timedelta(minutes=org.voice_max_call_minutes):
            _log(db, call, "event", f"The call reached its {org.voice_max_call_minutes}-minute limit.")
            msg = "We've reached the time limit for this call."
            _log_end(db, org, call, msg if org.handoff_number else msg + " Please call back later. Goodbye.")
            return _transfer_or_hang_up(org, msg)

    speech = (speech or "").strip()
    if not speech:
        _log(db, call, "event", "The caller didn't say anything the phone line could hear.")
        _log(db, call, "assistant", "Sorry, I didn't catch that. Could you say it again?")
        return _twiml(_gather(org, "Sorry, I didn't catch that. Could you say it again?"))
    if is_goodbye(speech):
        _log(db, call, "caller", speech)
        _log(db, call, "assistant", "Thanks for calling. Have a great day. Goodbye.")
        return _twiml(_say("Thanks for calling. Have a great day. Goodbye.") + "<Hangup/>")

    if call:
        call.turns += 1
    answer = rag.answer(db, org, speech)
    ticket = tickets.create(db, org, answer, channel="voice", caller=caller, call_id=call_id)  # commits
    _log(db, call, "caller", speech, ticket.id)

    if answer.handoff:
        if org.handoff_number:
            said = f"{answer.answer} Your ticket number is {ticket.id}."
            _log_end(db, org, call, said)
            return _twiml(_say(said) + f"<Dial>{escape(org.handoff_number)}</Dial>")
        said = f"{answer.answer} Our team will call you back shortly. Your ticket number is {ticket.id}. Goodbye."
        _log(db, call, "assistant", said, ticket.id)
        return _twiml(_say(said) + "<Hangup/>")
    _log(db, call, "assistant", answer.answer, ticket.id)
    _log(db, call, "assistant", "Is there anything else I can help you with?")
    return _twiml(_say(answer.answer) + _gather(org, "Is there anything else I can help you with?"))


def status(db: Session, org: Organization, call_id: str, call_status: str, duration: str = "") -> None:
    """The carrier's "call ended" webhook: store how long the call lasted."""
    call = _find_call(db, org, call_id)
    if call is None or call_status not in _ENDED:
        return
    try:
        seconds = max(0, int(float(duration))) if duration else None
    except ValueError:
        seconds = None
    if seconds is None:  # no duration sent: use our own clock
        seconds = max(0, int((_now() - call.started_at).total_seconds()))
    already_ended = call.ended_at is not None
    call.duration_seconds = seconds
    call.ended_at = _now()
    if call.status != "blocked":
        call.status = "completed"
    db.commit()
    if not already_ended:  # carriers can send "ended" more than once
        calls.finish(db, org, call)


def unknown_line() -> str:
    return _twiml(_say("Sorry, this number is not set up yet. Goodbye.") + "<Hangup/>")
