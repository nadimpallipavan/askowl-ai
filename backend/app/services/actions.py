"""Custom actions: AskOwl looks something up in the business's own system, like an order's status.

The business sets up an action with words that start it ("order", "tracking"), what to ask the customer
for ("order number") and an https address with {input} in it. When a customer asks, AskOwl asks for the
number if it wasn't in the message, calls the address with it (signed, so the business knows it's us),
and answers from what comes back, using only those facts. If the address fails, the team takes over.

Request the business receives:
    GET https://shop.example.com/askowl/orders/{input}
    X-AskOwl-Timestamp: 1734700000
    X-AskOwl-Signature: sha256=HMAC_SHA256(secret, "<timestamp>.<input>")
"""

import hashlib
import hmac
import json
import re
import secrets
import time
from datetime import datetime, timezone
from urllib.parse import quote

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Chat, CustomAction, Organization
from app.services import i18n, language, llm, webhooks

MAX_ACTIONS = 10
MAX_BODY = 50_000
KINDS = {
    "code": re.compile(r"(?<![\w-])(?=[A-Za-z0-9-]*\d)[A-Za-z0-9][A-Za-z0-9-]{2,29}(?![\w-])"),
    "number": re.compile(r"(?<!\d)\d{3,20}(?!\d)"),
    "email": re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"),
    "phone": re.compile(r"\+?\d[\d\s().-]{6,18}\d"),
}


class ActionError(Exception):
    """A rule was broken; the message is safe to show."""


# ---------------- Managing actions ----------------
def _keywords(text: str) -> str:
    words = [" ".join(w.lower().split()) for w in (text or "").split(",")]
    words = [w[:40] for w in words if len(w) >= 3]
    if not words:
        raise ActionError("Add at least one word that starts it, like: order, tracking.")
    return ",".join(dict.fromkeys(words))[:300]


def _check(url: str) -> str:
    url = (url or "").strip()
    if "{input}" not in url:
        raise ActionError("Put {input} in the address where the customer's answer goes.")
    try:
        webhooks.check_url(url.replace("{input}", "test"))
    except webhooks.WebhookError as e:
        raise ActionError(str(e)) from e
    return url


def to_dict(a: CustomAction) -> dict:
    return {
        "id": a.id,
        "name": a.name,
        "keywords": a.keywords.replace(",", ", "),
        "input_label": a.input_label,
        "input_kind": a.input_kind,
        "url": a.url,
        "secret": a.secret,
        "active": a.active,
        "uses": a.uses,
        "last_status": a.last_status,
        "last_used_at": a.last_used_at.isoformat() if a.last_used_at else None,
    }


def list_for(db: Session, org: Organization, active_only: bool = False) -> list[CustomAction]:
    q = select(CustomAction).where(CustomAction.org_id == org.id)
    if active_only:
        q = q.where(CustomAction.active.is_(True))
    return db.scalars(q.order_by(CustomAction.id)).all()


def save(db: Session, org: Organization, data: dict, action: CustomAction | None = None) -> CustomAction:
    if action is None and len(list_for(db, org)) >= MAX_ACTIONS:
        raise ActionError(f"You can have up to {MAX_ACTIONS} actions.")
    if data.get("input_kind", "code") not in KINDS:
        raise ActionError("Choose what the customer gives: a code, number, email or phone.")
    a = action or CustomAction(org_id=org.id, secret="act_" + secrets.token_urlsafe(24))
    a.name = " ".join((data.get("name") or "").split())[:60]
    if len(a.name) < 2:
        raise ActionError("Give the action a name, like Order status.")
    a.keywords = _keywords(data.get("keywords", ""))
    a.input_label = " ".join((data.get("input_label") or "").split())[:60] or "order number"
    a.input_kind = data.get("input_kind", "code")
    a.url = _check(data.get("url", ""))
    a.active = bool(data.get("active", True))
    db.add(a)
    db.commit()
    db.refresh(a)
    return a


def get(db: Session, org: Organization, action_id: int) -> CustomAction:
    a = db.get(CustomAction, action_id)
    if not a or a.org_id != org.id:
        raise LookupError
    return a


# ---------------- In a conversation ----------------
_NOT_A_LOOKUP = re.compile(
    r"\b(can|could|may|would) (i|we) (place an? |make an? )?order\b"
    r"|\b(want|like|wanna|need|going) to (place an? )?order\b"
    r"|\border (a|an|some|one|two|three|\d+)\b|\bhow much\b|\bcost\b|\bprice\b|\bhow do (i|you)\b",
    re.I,
)


def matches(a: CustomAction, text: str) -> bool:
    """The message is about looking something up ("where's my order?"), not placing an order, asking a price
    or complaining (those get the normal answer or a person)."""
    low = f" {text.lower()} "
    if not any(re.search(rf"(?<!\w){re.escape(k)}", low) for k in a.keywords.split(",") if k):
        return False
    if extract(a, text):  # a number is in the message: it's a lookup
        return True
    from app.services import rag

    return not _NOT_A_LOOKUP.search(text) and not rag.complaint(text)


def extract(a: CustomAction, text: str) -> str | None:
    m = KINDS.get(a.input_kind, KINDS["code"]).search(text or "")
    if not m:
        return None
    value = m.group(0).strip()
    return re.sub(r"[\s().-]", "", value) if a.input_kind == "phone" else value


def _label(a: CustomAction, lang: str) -> str:
    return i18n.business_text(a.input_label, "es") if lang == "es" else a.input_label


def handle(db: Session, org: Organization, chat: Chat, text: str, lang: str) -> str | None:
    """AskOwl's reply when the message is about a custom action, else None (the normal answer)."""
    acts = list_for(db, org, active_only=True)
    if not acts:
        return None
    if chat.pending_action_id:  # we asked for their number last time
        a = next((x for x in acts if x.id == chat.pending_action_id), None)
        chat.pending_action_id = None
        db.commit()
        if a:
            value = extract(a, text)
            if value:
                return run(db, org, chat, a, value, lang, text)
            if len(text) <= 40 and not any(matches(x, text) for x in acts) and "?" not in text:
                chat.pending_action_id = a.id  # looks like a mistyped number: ask once more
                db.commit()
                return i18n.say(lang, "action_again", label=_label(a, lang))
    for a in acts:
        if matches(a, text):
            value = extract(a, text)
            if value:
                return run(db, org, chat, a, value, lang, text)
            chat.pending_action_id = a.id
            db.commit()
            return i18n.say(lang, "action_ask", label=_label(a, lang))
    return None


def call(a: CustomAction, value: str) -> tuple[int, str]:
    """Ask the business's system. (status code, body text); status 0 = couldn't reach it."""
    url = a.url.replace("{input}", quote(value, safe=""))
    try:
        webhooks.check_url(url)  # checked again now: the address's computer may have changed
    except webhooks.WebhookError:
        return 0, ""
    ts = str(int(time.time()))
    sig = hmac.new(a.secret.encode(), f"{ts}.{value}".encode(), hashlib.sha256).hexdigest()
    headers = {
        "X-AskOwl-Timestamp": ts,
        "X-AskOwl-Signature": f"sha256={sig}",
        "Accept": "application/json",
        "User-Agent": "AskOwl-Actions/1.0",
    }
    try:
        with httpx.Client(timeout=8, follow_redirects=False) as client:
            with client.stream("GET", url, headers=headers) as r:
                body = b""
                for chunk in r.iter_bytes():
                    body += chunk
                    if len(body) > MAX_BODY:
                        break
                return r.status_code, body[:MAX_BODY].decode("utf-8", "replace")
    except httpx.HTTPError:
        return 0, ""


def _facts(body: str) -> str:
    """What came back, as readable lines (JSON flattened), for the AI or to show as it is."""
    try:
        data = json.loads(body)
    except ValueError:
        return " ".join(body.split())[:1500]
    lines: list[str] = []

    def walk(prefix: str, v) -> None:
        if len(lines) >= 40:
            return
        if isinstance(v, dict):
            for k, x in v.items():
                walk(f"{prefix} {k}".strip(), x)
        elif isinstance(v, list):
            for x in v[:10]:
                walk(prefix, x)
        elif v is not None and v != "":
            lines.append(f"{prefix.replace('_', ' ').strip().capitalize() or 'Result'}: {v}")

    walk("", data)
    return "\n".join(lines)[:2000]


PROMPT = """You are {org}'s virtual assistant. You looked up the customer's {label} "{value}" in {org}'s own
system, which returned the FACTS below. Answer the customer's message using only those facts, in {lang},
in one to three short sentences. If the facts say it wasn't found, say so kindly and ask them to check it.
Don't show field names, internal IDs, codes or anything that isn't useful to the customer. Never guess."""


def answer_from(org: Organization, a: CustomAction, value: str, facts: str, question: str, lang: str) -> str:
    from app.services import rag

    if llm.is_enabled():
        system = PROMPT.format(org=org.name, label=a.input_label, value=value, lang=language.name(lang))
        text = (llm.generate(system, f"FACTS:\n{facts}\n\nCUSTOMER: {question}", max_tokens=220) or "").strip()
        if text and rag.grounded(text, facts + "\n" + value, question):
            return text
    lead = f"Here's what I found for {a.input_label} {value}:"
    return i18n.say(lang, lead + "\n" + facts) if facts else i18n.say(lang, "action_failed")


def run(db: Session, org: Organization, chat: Chat | None, a: CustomAction, value: str, lang: str, question: str):
    with llm.for_business(org, db):
        status, body = call(a, value)
        a.uses += 1
        a.last_used_at = datetime.now(timezone.utc)
        ok = 200 <= status < 300 or status == 404
        a.last_status = f"{status} OK" if 200 <= status < 300 else (f"{status} not found" if status == 404 else
                        (f"Error {status}" if status else "Couldn't reach the address"))  # fmt: skip
        db.commit()
        facts = _facts(body) if ok else ""
        if not ok or not facts:
            if chat is not None and chat.status == "ai":
                chat.status = "waiting"  # the team looks it up instead
                db.commit()
            return i18n.say(lang, "action_failed")
        return answer_from(org, a, value, facts, question, lang)


def test(db: Session, org: Organization, a: CustomAction, value: str) -> dict:
    """For the settings page: what the business's address returns and what the customer would read."""
    with llm.for_business(org, db):
        status, body = call(a, value)
        facts = _facts(body) if (200 <= status < 300 or status == 404) else ""
        question = f"What's the status of my {a.input_label} {value}?"
        reply = answer_from(org, a, value, facts, question, "en") if facts else i18n.t("en", "action_failed")
    return {"status": status, "body": body[:2000], "answer": reply}
