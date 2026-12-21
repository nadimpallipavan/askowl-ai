"""Phone call records: the full transcript of each call, an outcome, and a short summary.

The summary is written when the carrier says the call ended. With an AI key (Anthropic or OpenAI) it's
written by the AI from the transcript; otherwise it's put together from what happened (questions asked,
how many were answered, handoffs and transfers, length), so it always works and never makes things up.
"""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import CallTurn, Organization, Ticket, VoiceCall
from app.services import llm

log = logging.getLogger(__name__)

OUTCOMES = {
    "answered": "Answered by AI",
    "handed_off": "Passed to your team",
    "transferred": "Transferred to your team",
    "no_question": "No question asked",
    "blocked": "Not answered (minute limit)",
    "spam": "Spam blocked",
}


def turns(db: Session, call: VoiceCall) -> list[CallTurn]:
    return list(db.scalars(select(CallTurn).where(CallTurn.call_pk == call.id).order_by(CallTurn.id)))


def _tickets(db: Session, org: Organization, call: VoiceCall) -> list[Ticket]:
    if not call.call_id:
        return []
    q = select(Ticket).where(Ticket.org_id == org.id, Ticket.call_id == call.call_id).order_by(Ticket.id)
    return list(db.scalars(q))


def outcome(call: VoiceCall, rows: list[CallTurn], tix: list[Ticket]) -> str:
    if call.status == "blocked":
        return "blocked"
    if call.status == "spam":
        return "spam"
    if any(r.speaker == "event" and r.text.startswith("Transferred") for r in rows):
        return "transferred"
    if any(t.status != "ai_resolved" for t in tix):
        return "handed_off"
    if not any(r.speaker == "caller" and r.ticket_id for r in rows):
        return "no_question"
    return "answered"


def length_text(seconds: int) -> str:
    m, s = divmod(max(0, seconds), 60)
    return f"{m} min {s} s" if m else f"{s} s"


def plain_summary(call: VoiceCall, rows: list[CallTurn], tix: list[Ticket], result: str) -> str:
    """A summary made only from facts in the record."""
    asked = [r.text for r in rows if r.speaker == "caller" and r.ticket_id]  # real questions, not "goodbye"
    who = "The caller"
    if result == "blocked":
        return "The call came in after this month's phone minutes were used up, so the assistant didn't answer."
    if result == "spam":
        return f"Spam call ended: {call.spam_reason or 'suspicious caller'}."
    if not asked:
        return f"{who} didn't ask a question." + (
            f" The call lasted {length_text(call.duration_seconds)}." if call.duration_seconds else ""
        )
    quoted = "; ".join(f"“{q[:120]}”" for q in asked[:3]) + (f" and {len(asked) - 3} more" if len(asked) > 3 else "")
    answered = sum(1 for t in tix if t.status == "ai_resolved")
    handed = [t for t in tix if t.status != "ai_resolved"]
    parts = [f"{who} asked {quoted}."]
    if answered:
        parts.append(
            f"AskOwl answered {answered} of {len(asked)}." if len(asked) > 1 or handed else "AskOwl answered it."
        )
    if handed:
        parts.append(f"Passed to the team as ticket #{handed[0].id}" + (" and others." if len(handed) > 1 else "."))
    if result == "transferred":
        parts.append("The call was transferred to the team.")
    if call.duration_seconds:
        parts.append(f"The call lasted {length_text(call.duration_seconds)}.")
    return " ".join(parts)


def ai_summary(org: Organization, rows: list[CallTurn]) -> str | None:
    if not llm.is_enabled() or not any(r.speaker == "caller" and r.ticket_id for r in rows):
        return None
    lines = "\n".join(
        f"{ {'assistant': 'Assistant', 'caller': 'Caller', 'event': 'Note'}[r.speaker] }: {r.text}" for r in rows
    )
    text = llm.generate(
        f"You summarise phone calls to {org.name} for its staff. Write 1-2 plain sentences: what the caller wanted, "
        "what they were told, and anything the team must do next. Use only facts in the transcript. "
        "If the transcript doesn't say something, leave it out.",
        lines[:12000],
        max_tokens=160,
    )
    return text.strip() if text else None


def finish(db: Session, org: Organization, call: VoiceCall) -> None:
    """Called once when the call ends: outcome, summary, and a webhook for connected systems. Never raises."""
    try:
        rows, tix = turns(db, call), _tickets(db, org, call)
        call.outcome = outcome(call, rows, tix)
        with llm.for_business(org, db):  # counted against this business's AI use
            written = ai_summary(org, rows)
        call.summary = (written or plain_summary(call, rows, tix, call.outcome))[:2000]
        db.commit()
        from app.services import webhooks

        if call.provider != "test":  # a test call from the dashboard isn't news for connected systems
            webhooks.emit(db, org.id, "call.ended", webhook_data(db, org, call))
            from app.services import notifications

            notifications.dispatch_call_summary(call.id)  # email the summary to owners and admins who want it
    except Exception:  # noqa: BLE001 - a summary must never break the phone line
        log.exception("call %s: summary failed", call.id)
        db.rollback()


def _speaker(r: CallTurn) -> str:
    return {"assistant": "AskOwl", "caller": "Caller", "event": ""}.get(r.speaker, "")


def to_dict(db: Session, org: Organization, call: VoiceCall, full: bool = False) -> dict:
    d = {
        "id": call.id,
        "caller": call.caller,
        "started_at": call.started_at.isoformat(),
        "ended_at": call.ended_at.isoformat() if call.ended_at else None,
        "seconds": call.duration_seconds,
        "length": length_text(call.duration_seconds) if call.ended_at else "",
        "status": call.status,
        "questions": call.turns,
        "outcome": call.outcome,
        "outcome_label": OUTCOMES.get(call.outcome, "In progress" if call.status == "in_progress" else ""),
        "summary": call.summary,
        "lang": call.lang or "en",
        "spam_reason": call.spam_reason,
        "test": call.provider == "test",
    }
    if full:
        rows, tix = turns(db, call), _tickets(db, org, call)
        if not call.summary:  # still going: a summary of what's happened so far
            d["summary"] = plain_summary(call, rows, tix, outcome(call, rows, tix))
        d["transcript"] = [
            {
                "speaker": r.speaker,
                "name": _speaker(r),
                "text": r.text,
                "ticket_id": r.ticket_id,
                "at": r.created_at.isoformat(),
            }
            for r in rows
        ]
        d["tickets"] = [{"id": t.id, "status": t.status, "question": t.question} for t in tix]
    return d


def list_for(db: Session, org: Organization, days: int = 30, call_id: str = "") -> list[dict]:
    q = select(VoiceCall).where(VoiceCall.org_id == org.id)
    if call_id:
        q = q.where(VoiceCall.call_id == call_id)
    else:
        q = q.where(VoiceCall.started_at >= datetime.now(UTC) - timedelta(days=days))
    return [to_dict(db, org, c) for c in db.scalars(q.order_by(VoiceCall.started_at.desc()).limit(300))]


def get(db: Session, org: Organization, call_pk: int) -> VoiceCall:
    call = db.get(VoiceCall, call_pk)
    if not call or call.org_id != org.id:
        raise LookupError
    return call


def webhook_data(db: Session, org: Organization, call: VoiceCall) -> dict:
    from app.core import config

    d = to_dict(db, org, call, full=True)
    d["transcript"] = [{"speaker": t["speaker"], "text": t["text"]} for t in d["transcript"]]
    d["link"] = config.app_url("calls")
    return d
