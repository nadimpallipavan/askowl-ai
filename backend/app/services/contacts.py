"""Contacts: one profile per customer, gathered from every channel.

A customer is recognised by their email address or phone number. Everything that carries the same one is theirs:
website chats where they left it, questions passed to the team, calls from that number, and bookings. Nothing
has to be kept in sync: the profile is put together when it's opened, and only the team's own notes, tags and
a corrected name are stored (table contacts).
"""

import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Appointment, Chat, Contact, Organization, Ticket, VoiceCall

LOOKBACK_DAYS = 365
MAX_ROWS = 5000
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def key_of(value: str) -> str:
    """ "e:ana@example.com" for an email, "p:5615550142" for a phone number, "" for anything else."""
    v = (value or "").strip()
    if _EMAIL.match(v):
        return "e:" + v.lower()
    digits = re.sub(r"\D", "", v)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]  # +1 (561) 555-0142 and 561-555-0142 are the same person
    return "p:" + digits if 7 <= len(digits) <= 15 else ""


def _aware(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def _since() -> datetime:
    return datetime.now(UTC) - timedelta(days=LOOKBACK_DAYS)


def _records(db: Session, org: Organization):
    """Every customer touch that carries an email or phone number: (key, raw value, name, kind, row, when)."""
    since = _since()
    tickets = db.scalars(
        select(Ticket)
        .where(Ticket.org_id == org.id, Ticket.channel != "playground", Ticket.created_at >= since)
        .order_by(Ticket.id.desc())
        .limit(MAX_ROWS)
    ).all()
    for t in tickets:
        for raw in (t.contact, t.caller):
            k = key_of(raw)
            if k:
                yield k, raw, t.contact_name, "ticket", t, t.created_at
    for c in db.scalars(
        select(Chat).where(Chat.org_id == org.id, Chat.visitor_contact != "", Chat.created_at >= since).limit(MAX_ROWS)
    ):
        k = key_of(c.visitor_contact)
        if k:
            yield k, c.visitor_contact, c.visitor_name, "chat", c, c.created_at
    for a in db.scalars(
        select(Appointment).where(Appointment.org_id == org.id, Appointment.created_at >= since).limit(MAX_ROWS)
    ):
        k = key_of(a.customer_contact)
        if k:
            yield k, a.customer_contact, a.customer_name, "booking", a, a.created_at
    for v in db.scalars(
        select(VoiceCall)
        .where(VoiceCall.org_id == org.id, VoiceCall.started_at >= since, VoiceCall.status != "spam")
        .limit(MAX_ROWS)
    ):
        k = key_of(v.caller)
        if k:
            yield k, v.caller, "", "call", v, v.started_at


def _saved(db: Session, org: Organization) -> dict[str, Contact]:
    return {c.key: c for c in db.scalars(select(Contact).where(Contact.org_id == org.id))}


def list_for(db: Session, org: Organization, q: str = "", tag: str = "") -> list[dict]:
    people: dict[str, dict] = {}
    for k, raw, name, kind, row, when in _records(db, org):
        p = people.setdefault(
            k,
            {
                "key": k,
                "name": "",
                "email": "",
                "phone": "",
                "first": when,
                "last": when,
                "chats": set(),
                "calls": 0,
                "bookings": 0,
                "questions": 0,
                "open": False,
            },
        )
        when = _aware(when)
        p["first"], p["last"] = min(_aware(p["first"]), when), max(_aware(p["last"]), when)
        if name and not p["name"]:
            p["name"] = name
        if k.startswith("e:"):
            p["email"] = k[2:]
        else:
            p["phone"] = p["phone"] or raw.strip()
        if kind == "ticket":
            p["questions"] += 1
            p["open"] = p["open"] or row.status == "handoff"
            if row.chat_id:
                p["chats"].add(row.chat_id)
        elif kind == "chat":
            p["chats"].add(row.id)
        elif kind == "booking":
            p["bookings"] += 1
        elif kind == "call":
            p["calls"] += 1
    saved = _saved(db, org)
    out = []
    for k, p in people.items():
        s = saved.get(k)
        item = p | {
            "name": (s.name if s and s.name else p["name"]),
            "tags": _tags(s.tags) if s else [],
            "has_notes": bool(s and s.notes),
            "chats": len(p["chats"]),
            "first": _aware(p["first"]).isoformat(),
            "last": _aware(p["last"]).isoformat(),
        }
        out.append(item)
    if q.strip():
        out = [i for i in out if _matches(i, q)]
    if tag:
        out = [i for i in out if tag in i["tags"]]
    return sorted(out, key=lambda i: i["last"], reverse=True)


def _matches(item: dict, q: str) -> bool:
    """Search by name, email, or any 3+ digits of the phone number."""
    ql, digits = q.strip().lower(), re.sub(r"\D", "", q)
    if ql in (item["name"] or "").lower() or ql in item["email"]:
        return True
    return len(digits) >= 3 and digits in re.sub(r"\D", "", item["phone"])


def _tags(raw: str) -> list[str]:
    return [t for t in (raw or "").split(",") if t]


def clean_tags(tags: list[str]) -> str:
    seen: list[str] = []
    for t in tags:
        t = " ".join(str(t).split())[:24]
        if t and t.lower() not in [x.lower() for x in seen]:
            seen.append(t)
    return ",".join(seen[:8])


def profile(db: Session, org: Organization, key: str) -> dict:
    """The customer's details and everything that happened with them, newest first."""
    from app.services import inbox

    items = [r for r in _records(db, org) if r[0] == key]
    if not items:
        raise LookupError
    summary = next(i for i in list_for(db, org) if i["key"] == key)
    saved = _saved(db, org).get(key)
    timeline, seen_refs = [], set()
    for _k, _raw, _name, kind, row, _when in items:
        if kind in ("ticket", "chat"):
            ref = (
                f"chat:{row.chat_id}"
                if kind == "ticket" and row.chat_id
                else (f"chat:{row.id}" if kind == "chat" else f"ticket:{row.id}")
            )
            if ref in seen_refs:
                continue
            seen_refs.add(ref)
            try:
                d = inbox.detail(db, org, ref)
            except LookupError:
                continue
            timeline.append(
                {
                    "kind": "conversation",
                    "ref": ref,
                    "at": d["last_at"],
                    "channel": d["channel"],
                    "title": d["question"] or "Website chat",
                    "status": d["status"],
                    "handler": d["handler"]["name"] if d["handler"] else "",
                    "rating": d["chat"]["rating"] if d.get("chat") else None,
                }
            )
        elif kind == "booking":
            timeline.append(
                {
                    "kind": "booking",
                    "id": row.id,
                    "at": _aware(row.created_at).isoformat(),
                    "title": row.service_name,
                    "start": _aware(row.start_at).isoformat(),
                    "status": row.status,
                }
            )
        elif kind == "call":
            timeline.append(
                {
                    "kind": "call",
                    "id": row.id,
                    "at": _aware(row.started_at).isoformat(),
                    "title": row.summary or "Phone call",
                    "seconds": row.duration_seconds,
                    "outcome": row.outcome,
                }
            )
    timeline.sort(key=lambda e: e["at"], reverse=True)
    return summary | {
        "notes": saved.notes if saved else "",
        "timeline": timeline,
    }


def save(db: Session, org: Organization, key: str, name: str, notes: str, tags: list[str]) -> dict:
    if not any(r[0] == key for r in _records(db, org)):
        raise LookupError
    c = _saved(db, org).get(key)
    if c is None:
        c = Contact(org_id=org.id, key=key)
        db.add(c)
    c.name, c.notes, c.tags = " ".join(name.split())[:100], notes.strip()[:5000], clean_tags(tags)
    db.commit()
    return profile(db, org, key)
