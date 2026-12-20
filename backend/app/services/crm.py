"""AskOwl HQ's CRM: everything about one business on one page (like a Stripe customer page or a HubSpot
company record), leads from AskOwl's own website chat, and follow-ups.

Business-level information only: what a business set up and how much it uses AskOwl, never the content of
its customers' conversations. Leads are different: they are people who talked to AskOwl itself.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import config
from app.db.models import CrmNote, Document, Organization, Ticket, User, VoiceCall
from app.services import hq, install, plans


class CrmError(Exception):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime | None) -> datetime | None:
    return dt.replace(tzinfo=UTC) if dt is not None and dt.tzinfo is None else dt


def _iso(dt: datetime | None) -> str | None:
    dt = _aware(dt)
    return dt.isoformat() if dt else None


def _n(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"


def _first(db: Session, column, *where) -> datetime | None:
    return db.scalar(select(func.min(column)).where(*where))


# ---------------------------------------------------------------- stage and health


def stage(row: dict) -> str:
    """Where the business is in its life with AskOwl, in plain words."""
    if row["status"] == "past_due":
        return "At risk"
    if not row["answering"]:
        return "Paused"
    if row["status"] == "early_access":
        return "Free access"
    if row["status"] == "active":
        quiet = not row["last_activity"] or _aware(datetime.fromisoformat(row["last_activity"])) < _now() - timedelta(
            days=14
        )
        return "At risk" if quiet else "Paying customer"
    if row["went_live"]:
        return "Trial, live"
    if row["documents"]:
        return "Trial, setting up"
    return "New sign-up"


def health(row: dict, tested: bool) -> dict:
    """0-100: set up (50), recently used (25), answers well (25). With the reasons, so it's actionable."""
    score, good, bad = 0, [], []
    if row["documents"]:
        score += 20
        good.append("Has knowledge")
    else:
        bad.append("No documents or website imported yet")
    if tested:
        score += 10
    else:
        bad.append("Hasn't tried the assistant yet")
    if row["went_live"]:
        score += 20
        good.append("Live with real customers")
    else:
        bad.append("Not on a website or phone line yet")
    last = _aware(datetime.fromisoformat(row["last_activity"])) if row["last_activity"] else None
    if last and last > _now() - timedelta(days=7):
        score += 25
        good.append("Used in the last 7 days")
    elif last and last > _now() - timedelta(days=30):
        score += 10
        bad.append("Quiet for over a week")
    else:
        bad.append("No conversations in 30 days")
    convs, solved = row["conversations_30d"], row["solved_30d"]
    if convs >= 5:
        rate = solved / convs
        score += round(25 * rate)
        (good if rate >= 0.7 else bad).append(f"AI answers {round(rate * 100)}% on its own")
    else:
        score += 12  # too few conversations to judge
    if row["status"] == "past_due":
        bad.insert(0, "Payment failed")
    if row["status"] == "trial" and row["days_left"] is not None and row["days_left"] <= 3:
        bad.insert(0, f"Trial ends in {row['days_left']} day{'s' if row['days_left'] != 1 else ''}")
    score = max(0, min(100, score))
    label = "Healthy" if score >= 70 else "Needs a nudge" if score >= 40 else "At risk"
    return {"score": score, "label": label, "good": good, "bad": bad}


# ---------------------------------------------------------------- the record


def _row(db: Session, org_id: int) -> dict:
    row = next((r for r in hq.businesses(db) if r["id"] == org_id), None)
    if row is None:
        raise CrmError("No such business.")
    return row


def _note(n: CrmNote) -> dict:
    return {
        "id": n.id,
        "kind": n.kind,
        "body": n.body,
        "author": n.author,
        "due_at": _iso(n.due_at),
        "done": n.done_at is not None,
        "created_at": _iso(n.created_at),
    }


def record(db: Session, org_id: int) -> dict:
    row = _row(db, org_id)
    org = db.get(Organization, org_id)
    team = [
        {"name": u.name, "email": u.email, "role": u.role, "since": _iso(u.created_at)}
        for u in db.scalars(select(User).where(User.org_id == org_id).order_by(User.id))
    ]
    real = Ticket.channel.in_(("web", "voice", "api"))
    first_doc = _first(db, Document.created_at, Document.org_id == org_id)
    first_try = _first(db, Ticket.created_at, Ticket.org_id == org_id, Ticket.channel == "playground")
    first_real = _first(db, Ticket.created_at, Ticket.org_id == org_id, real)
    first_call = _first(db, VoiceCall.started_at, VoiceCall.org_id == org_id, VoiceCall.provider != "test")
    since = _now() - timedelta(days=30)
    by_channel = dict(
        db.execute(
            select(Ticket.channel, func.count(Ticket.id))
            .where(Ticket.org_id == org_id, Ticket.created_at >= since, Ticket.channel != "playground")
            .group_by(Ticket.channel)
        ).all()
    )
    seen = install.status(org)
    notes = db.scalars(select(CrmNote).where(CrmNote.org_id == org_id).order_by(CrmNote.created_at.desc())).all()

    timeline = [{"at": _iso(org.created_at), "what": f"Signed up as {org.name}", "kind": "milestone"}]
    if first_doc:
        timeline.append({"at": _iso(first_doc), "what": "Added their first document", "kind": "milestone"})
    if first_try:
        timeline.append({"at": _iso(first_try), "what": "Tried the assistant for the first time", "kind": "milestone"})
    if first_real:
        timeline.append({"at": _iso(first_real), "what": "First real customer conversation", "kind": "milestone"})
    if first_call:
        timeline.append({"at": _iso(first_call), "what": "First real phone call", "kind": "milestone"})
    if seen["widget_seen_at"]:
        timeline.append(
            {"at": seen["widget_seen_at"], "what": f"Chat seen on {seen['widget_host']}", "kind": "milestone"}
        )
    for n in notes:
        if n.kind in ("event", "note"):
            timeline.append({"at": _iso(n.created_at), "what": n.body, "kind": n.kind, "by": n.author})
    timeline.sort(key=lambda e: e["at"] or "", reverse=True)

    st = plans.state(org)
    return {
        "business": row
        | {
            "stage": stage(row),
            "tags": [t for t in (org.crm_tags or "").split(",") if t],
            "billing": {
                "interval": org.billing_interval or "",
                "subscription_status": org.subscription_status or "",
                "period_end": _iso(org.current_period_end),
                "trial_ends_at": _iso(org.trial_ends_at),
                "stripe_customer": bool(org.stripe_customer_id),
                "answering": st["answering"],
            },
        },
        "health": health(row, bool(first_try)),
        "setup": [
            {"step": "Added knowledge", "done": bool(row["documents"]), "detail": _n(row["documents"], "document")},
            {"step": "Tried the assistant", "done": bool(first_try), "detail": ""},
            {
                "step": "Chat on their website",
                "done": bool(seen["widget_host"]),
                "detail": seen["widget_host"] or "not seen yet",
            },
            {
                "step": "Phone line",
                "done": install.phone_connected(db, org),
                "detail": _n(row["numbers"], "AskOwl number"),
            },
        ],
        "usage": {
            "conversations_30d": row["conversations_30d"],
            "by_channel": {
                "Website chat": by_channel.get("web", 0),
                "Phone": by_channel.get("voice", 0),
                "API": by_channel.get("api", 0),
            },
            "ai_resolution": round(row["solved_30d"] / row["conversations_30d"], 3)
            if row["conversations_30d"]
            else None,
        },
        "team": team,
        "timeline": timeline[:60],
        "tasks": [_note(n) for n in notes if n.kind == "task"],
        "notes": [_note(n) for n in notes if n.kind == "note"],
    }


# ---------------------------------------------------------------- notes, follow-ups, tags, events


def add(db: Session, by: User, body: str, org_id: int | None = None, lead_id: int | None = None,
        due_at: datetime | None = None) -> dict:  # fmt: skip
    body = (body or "").strip()
    if not body:
        raise CrmError("Write something first.")
    if org_id is not None and db.get(Organization, org_id) is None:
        raise CrmError("No such business.")
    if lead_id is not None and _lead_ticket(db, lead_id) is None:
        raise CrmError("No such lead.")
    n = CrmNote(
        org_id=org_id, lead_ticket_id=lead_id, kind="task" if due_at else "note", body=body[:4000],
        author=by.email, due_at=due_at,
    )  # fmt: skip
    db.add(n)
    db.commit()
    return _note(n)


def event(db: Session, org_id: int, what: str, by: User) -> None:
    """Record an HQ action on the business's timeline (extend trial, free access, ...)."""
    db.add(CrmNote(org_id=org_id, kind="event", body=what[:4000], author=by.email))
    db.commit()


def set_done(db: Session, note_id: int, done: bool) -> dict:
    n = db.get(CrmNote, note_id)
    if n is None or n.kind != "task":
        raise CrmError("No such follow-up.")
    n.done_at = _now() if done else None
    db.commit()
    return _note(n)


def delete(db: Session, note_id: int, by: User) -> None:
    n = db.get(CrmNote, note_id)
    if n is None or n.kind == "event":
        raise CrmError("No such note.")  # the activity log can't be edited
    db.delete(n)
    db.commit()


def set_tags(db: Session, org_id: int, tags: list[str]) -> list[str]:
    org = db.get(Organization, org_id)
    if org is None:
        raise CrmError("No such business.")
    clean = []
    for t in tags:
        t = " ".join(str(t).replace(",", " ").split())[:30]
        if t and t.lower() not in (c.lower() for c in clean):
            clean.append(t)
    org.crm_tags = ",".join(clean[:8])
    db.commit()
    return clean[:8]


def followups(db: Session) -> list[dict]:
    """Open follow-ups across all businesses and leads, soonest first."""
    rows = db.scalars(
        select(CrmNote).where(CrmNote.kind == "task", CrmNote.done_at.is_(None)).order_by(CrmNote.due_at)
    ).all()
    names = {
        o.id: o.name
        for o in db.scalars(select(Organization).where(Organization.id.in_({r.org_id for r in rows if r.org_id})))
    }
    leads = {
        t.id: (t.contact_name or t.contact)
        for t in db.scalars(select(Ticket).where(Ticket.id.in_({r.lead_ticket_id for r in rows if r.lead_ticket_id})))
    }
    now = _now()
    out = []
    for r in rows:
        due = _aware(r.due_at)
        out.append(
            _note(r)
            | {
                "org_id": r.org_id,
                "lead_id": r.lead_ticket_id,
                "about": names.get(r.org_id) or leads.get(r.lead_ticket_id) or "",
                "overdue": bool(due and due.date() < now.date()),
                "today": bool(due and due.date() == now.date()),
            }
        )
    return out


# ---------------------------------------------------------------- leads from AskOwl's own website chat


def _home(db: Session) -> Organization | None:
    if not config.DEMO_BUSINESS:
        return None
    return db.scalar(select(Organization).where(Organization.slug == config.DEMO_BUSINESS))


def _lead_ticket(db: Session, ticket_id: int) -> Ticket | None:
    home = _home(db)
    t = db.get(Ticket, ticket_id)
    return t if home is not None and t is not None and t.org_id == home.id and t.contact else None


def leads(db: Session, limit: int = 100) -> dict:
    """People who left their email or phone in the chat on AskOwl's homepage, newest first, and whether
    they went on to sign up."""
    home = _home(db)
    if home is None:
        return {"enabled": False, "leads": []}
    tickets = db.scalars(
        select(Ticket)
        .where(Ticket.org_id == home.id, Ticket.contact != "", Ticket.channel != "playground")
        .order_by(Ticket.created_at.desc())
        .limit(limit)
    ).all()
    emails = {t.contact.strip().lower() for t in tickets if "@" in t.contact}
    signed = dict(
        db.execute(
            select(func.lower(User.email), Organization.name)
            .join(Organization, Organization.id == User.org_id)
            .where(func.lower(User.email).in_(emails))
        ).all()
    ) if emails else {}  # fmt: skip
    notes: dict[int, int] = dict(
        db.execute(
            select(CrmNote.lead_ticket_id, func.count(CrmNote.id))
            .where(CrmNote.lead_ticket_id.in_([t.id for t in tickets]))
            .group_by(CrmNote.lead_ticket_id)
        ).all()
    ) if tickets else {}  # fmt: skip
    return {
        "enabled": True,
        "home": home.slug,
        "leads": [
            {
                "id": t.id,
                "name": t.contact_name,
                "contact": t.contact,
                "question": (t.question_en or t.question)[:300],
                "created_at": _iso(t.created_at),
                "status": t.status,
                "signed_up_as": signed.get(t.contact.strip().lower(), ""),
                "notes": notes.get(t.id, 0),
            }
            for t in tickets
        ],
    }


def lead_notes(db: Session, ticket_id: int) -> list[dict]:
    if _lead_ticket(db, ticket_id) is None:
        raise CrmError("No such lead.")
    rows = db.scalars(select(CrmNote).where(CrmNote.lead_ticket_id == ticket_id).order_by(CrmNote.created_at.desc()))
    return [_note(n) for n in rows]
