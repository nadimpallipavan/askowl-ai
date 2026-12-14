"""Intake questions: what a business wants to know before its team takes over a conversation.

Each business can set up to 6 questions. In the website chat they appear in the contact form after a
handoff; on the phone AskOwl asks them out loud before transferring the call or ending it. The answers are
saved on the ticket with the question as it was worded at the time.

Kinds: text (short answer), long (longer answer), phone, email, choice (pick one of a few options).
On the phone only text, long and choice are asked; the caller's number is already known, and spelling an
email address out loud doesn't work well.
"""

import json
import re
import secrets

from app.db.models import Organization

KINDS = {"text", "long", "phone", "email", "choice"}
CHANNELS = {"both", "web", "phone"}
MAX_QUESTIONS = 6
PHONE_KINDS = {"text", "long", "choice"}
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PHONE = re.compile(r"^[+()\d][\d\s().-]{5,}$")


class IntakeError(Exception):
    """The message is safe to show."""


def _clean(s, n: int) -> str:
    return " ".join(str(s or "").split())[:n]


def parse(raw: list) -> list[dict]:
    """Check questions sent from Settings and return the cleaned list to save."""
    if not isinstance(raw, list):
        raise IntakeError("Questions must be a list.")
    if len(raw) > MAX_QUESTIONS:
        raise IntakeError(f"You can ask up to {MAX_QUESTIONS} questions.")
    out, seen = [], set()
    for i, q in enumerate(raw, 1):
        if not isinstance(q, dict):
            raise IntakeError("Each question needs some text.")
        label = _clean(q.get("label"), 200)
        if len(label) < 3:
            raise IntakeError(f"Question {i} needs some text.")
        kind = q.get("kind") if q.get("kind") in KINDS else "text"
        channel = q.get("channel") if q.get("channel") in CHANNELS else "both"
        qid = str(q.get("id") or "")
        if not re.fullmatch(r"[a-z0-9]{2,16}", qid) or qid in seen:
            qid = "q" + secrets.token_hex(4)
        seen.add(qid)
        item = {"id": qid, "label": label, "kind": kind, "required": bool(q.get("required")), "channel": channel}
        if kind == "choice":
            opts = [o for o in (_clean(o, 60) for o in (q.get("options") or [])) if o]
            opts = list(dict.fromkeys(opts))
            if not 2 <= len(opts) <= 10:
                raise IntakeError(f"Question {i}: give between 2 and 10 options to choose from.")
            item["options"] = opts
        out.append(item)
    return out


def questions(org: Organization, channel: str | None = None) -> list[dict]:
    try:
        qs = json.loads(org.intake_questions or "[]")
    except ValueError:
        qs = []
    if channel == "web":
        return [q for q in qs if q.get("channel") in ("both", "web")]
    if channel == "phone":
        return [q for q in qs if q.get("channel") in ("both", "phone") and q.get("kind") in PHONE_KINDS]
    return qs


def answers_for_web(org: Organization, given: dict) -> list[dict]:
    """Check the chat form's answers. Returns [{"id", "q", "a"}] for questions that were answered."""
    given = given if isinstance(given, dict) else {}
    out = []
    for q in questions(org, "web"):
        a = _clean(given.get(q["id"]), 1000 if q["kind"] == "long" else 300)
        if not a:
            if q["required"]:
                raise IntakeError(f"Please answer: {q['label']}")
            continue
        if q["kind"] == "email" and not _EMAIL.match(a):
            raise IntakeError(f"Please enter a valid email address for: {q['label']}")
        if q["kind"] == "phone" and not _PHONE.match(a):
            raise IntakeError(f"Please enter a valid phone number for: {q['label']}")
        if q["kind"] == "choice" and a not in q.get("options", []):
            raise IntakeError(f"Please pick one of the options for: {q['label']}")
        out.append({"id": q["id"], "q": q["label"], "a": a})
    return out


def spoken(q: dict, lang: str = "en") -> str:
    """How a question is asked on the phone (in the caller's language)."""
    from app.services import i18n

    if lang == "en":
        text = q["label"]
        if q["kind"] == "choice":
            opts = q.get("options", [])
            text += " You can say " + (", ".join(opts[:-1]) + " or " + opts[-1] if len(opts) > 1 else opts[0]) + "."
        return text
    text = i18n.business_text(q["label"], lang)
    if q["kind"] == "choice":
        opts = [i18n.business_text(o, lang) for o in q.get("options", [])]
        joined = ", ".join(opts[:-1]) + f" {i18n.t(lang, 'or')} " + opts[-1] if len(opts) > 1 else opts[0]
        text += " " + i18n.t(lang, "call_options", options=joined)
    return text


def localized(q: dict, lang: str) -> dict:
    """A question for the chat form in the visitor's language. Options keep their original value."""
    from app.services import i18n

    out = {k: q.get(k) for k in ("id", "label", "kind", "required", "options") if k in q}
    if lang != "en":
        out["label"] = i18n.business_text(q["label"], lang)
        if q.get("options"):
            out["option_labels"] = [i18n.business_text(o, lang) for o in q["options"]]
    return out


def match_choice(q: dict, said: str, lang: str = "en") -> str:
    """On the phone: match what the caller said to one of the options (or its translation), or keep their words."""
    from app.services import i18n

    s = said.lower()
    for o in q.get("options", []):
        if o.lower() in s or (lang != "en" and i18n.business_text(o, lang).lower() in s):
            return o
    return _clean(said, 300)


def summary(items: list[dict]) -> str:
    return "; ".join(f"{x['q']} {x['a']}" for x in items)
