"""Give each customer who needs a person to someone on the team, automatically.

Who can take customers: team members whose status is Available and whose dashboard is open (it checks in every
few seconds, see /api/pulse), and who are handling fewer than the business's limit (agent_capacity, 3 by
default). Among them, the one handling the fewest customers gets the next one; ties go to whoever has waited
longest since their last customer.

If nobody can take it, the customer waits in the queue (unassigned) and is told to leave their email or phone
number. The moment someone frees up (opens the dashboard, sets themselves Available, or finishes a customer),
the longest-waiting customer is given to them, and they get a notification.
"""

import logging
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Chat, ChatMessage, Organization, Ticket, TicketEvent, User

log = logging.getLogger(__name__)

ONLINE_SECONDS = 90  # the dashboard checks in every 4 s (30 s in a background tab)
SEEN_WRITE_SECONDS = 30  # don't write last_seen_at on every check
STATUSES = ("available", "away")
ROUTED_CHANNELS = ("web", "voice", "api")


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(d: datetime | None) -> datetime | None:
    return None if d is None else (d if d.tzinfo else d.replace(tzinfo=UTC))


def online(user: User) -> bool:
    seen = _aware(user.last_seen_at)
    return bool(seen and (_now() - seen).total_seconds() < ONLINE_SECONDS)


def seen(db: Session, user: User) -> None:
    """The dashboard checked in."""
    last = _aware(user.last_seen_at)
    if last is None or (_now() - last).total_seconds() > SEEN_WRITE_SECONDS:
        user.last_seen_at = _now()
        db.commit()


def _ref(t: Ticket) -> str:
    return f"chat:{t.chat_id}" if t.chat_id else f"ticket:{t.id}"


def _open(db: Session, org: Organization) -> list[Ticket]:
    return db.scalars(
        select(Ticket)
        .where(Ticket.org_id == org.id, Ticket.status == "handoff", Ticket.channel.in_(ROUTED_CHANNELS))
        .order_by(Ticket.id)
    ).all()


def loads(db: Session, org: Organization, rows: list[Ticket] | None = None) -> dict[int, int]:
    """How many customers (conversations) each person is handling right now."""
    rows = _open(db, org) if rows is None else rows
    refs: dict[int, set[str]] = {}
    for t in rows:
        if t.assigned_to_id:
            refs.setdefault(t.assigned_to_id, set()).add(_ref(t))
    for c in db.scalars(select(Chat).where(Chat.org_id == org.id, Chat.status == "human", Chat.agent_id.isnot(None))):
        refs.setdefault(c.agent_id, set()).add(f"chat:{c.id}")
    return {uid: len(r) for uid, r in refs.items()}


def state(user: User, load: int, capacity: int) -> str:
    """offline | away | busy | available, as the owner sees it."""
    if not online(user):
        return "offline"
    if user.agent_status == "away":
        return "away"
    return "busy" if load >= capacity else "available"


def _pick(db: Session, org: Organization, load: dict[int, int]) -> User | None:
    capacity = max(1, org.agent_capacity or 3)
    people = db.scalars(select(User).where(User.org_id == org.id, User.agent_status == "available")).all()
    free = [u for u in people if online(u) and load.get(u.id, 0) < capacity]
    if not free:
        return None
    oldest = datetime(1970, 1, 1, tzinfo=UTC)
    return min(free, key=lambda u: (load.get(u.id, 0), _aware(u.last_assigned_at) or oldest, u.id))


def _give(db: Session, rows: list[Ticket], person: User) -> None:
    from app.services import tickets

    for t in rows:
        if not t.assigned_to_id:
            tickets.assign(db, None, t, person.id)  # no actor: the history says AskOwl assigned it
    person.last_assigned_at = _now()
    db.commit()


def route(db: Session, org: Organization, t: Ticket) -> User | None:
    """A customer just asked for a person: give them to someone, or leave them in the queue."""
    if t.status != "handoff" or t.channel not in ROUTED_CHANNELS or t.assigned_to_id:
        return None
    if t.chat_id:  # a second question in a chat goes to whoever already has the customer
        chat = db.get(Chat, t.chat_id)
        same = db.scalars(
            select(Ticket).where(
                Ticket.chat_id == t.chat_id,
                Ticket.id != t.id,
                Ticket.status == "handoff",
                Ticket.assigned_to_id.isnot(None),
            )
        ).first()
        owner_id = (chat.agent_id if chat and chat.status == "human" else None) or (
            same.assigned_to_id if same else None
        )
        if owner_id:
            person = db.get(User, owner_id)
            if person:
                _give(db, [t], person)
                return person
    person = _pick(db, org, loads(db, org))
    if person:
        _give(db, [t], person)
    return person


def drain(db: Session, org: Organization) -> int:
    """Give waiting customers (oldest first) to whoever is free now. Returns how many were given out."""
    rows = _open(db, org)
    waiting: dict[str, list[Ticket]] = {}
    for t in rows:
        if not t.assigned_to_id:
            waiting.setdefault(_ref(t), []).append(t)
    if not waiting:
        return 0
    load, given = loads(db, org, rows), 0
    for group in sorted(waiting.values(), key=lambda g: g[0].created_at):
        chat = db.get(Chat, group[0].chat_id) if group[0].chat_id else None
        if chat and chat.status == "human":  # someone is already talking with them
            continue
        person = _pick(db, org, load)
        if not person:
            break
        _give(db, group, person)
        load[person.id] = load.get(person.id, 0) + 1
        given += 1
        notify_assigned(db, org, group[-1], person, waited=True)
    return given


def maybe_drain(db: Session, org: Organization, user: User) -> int:
    """Cheap check from the dashboard's live updates: only drains when this person could take someone."""
    if user.agent_status != "available":
        return 0
    has_waiting = db.scalar(
        select(Ticket.id)
        .where(
            Ticket.org_id == org.id,
            Ticket.status == "handoff",
            Ticket.channel.in_(ROUTED_CHANNELS),
            Ticket.assigned_to_id.is_(None),
        )
        .limit(1)
    )
    return drain(db, org) if has_waiting else 0


def set_status(db: Session, org: Organization, user: User, status: str) -> None:
    if status not in STATUSES:
        raise ValueError(status)
    user.agent_status = status
    user.last_seen_at = _now()
    db.commit()
    if status == "available":
        drain(db, org)


def notify_assigned(db: Session, org: Organization, t: Ticket, person: User, waited: bool = False) -> None:
    """Tell the person a customer is now theirs: phone notification, and email if they get alerts."""
    from app.services import notifications, push

    who = t.contact_name or ("A caller" if t.channel == "voice" else "A website visitor")
    title = f"{who} was waiting for you" if waited else f"{who} is yours"
    push.notify(db, t.org_id, [person.id], title, t.question, "inbox", f"ticket-{t.id}")
    if waited:  # a new handoff already sends its alert email; a customer from the queue needs one too
        notifications.dispatch(t.id)


def customer_note(org: Organization, person: User | None, lang: str) -> str:
    """What the customer sees in the chat after asking for a person."""
    from app.services import i18n

    if person:
        first = (person.name or person.email.split("@")[0]).split(" ")[0]
        return i18n.t(lang, "routed", name=first)
    return i18n.t(lang, "queued")


def team(db: Session, org: Organization) -> list[dict]:
    """Everyone on the team, what they're doing now, and their replies today (for the owner)."""
    capacity = max(1, org.agent_capacity or 3)
    load = loads(db, org)
    from zoneinfo import ZoneInfo

    try:
        tz = ZoneInfo(org.timezone or "America/New_York")
    except Exception:  # noqa: BLE001 - a bad zone name falls back to UTC
        tz = UTC
    start = datetime.now(tz).replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)  # their midnight
    people = db.scalars(select(User).where(User.org_id == org.id).order_by(User.name, User.email)).all()
    ids = [u.id for u in people]
    replies: dict[int, int] = {}
    if ids:
        for uid in db.scalars(
            select(TicketEvent.user_id).where(
                TicketEvent.user_id.in_(ids), TicketEvent.kind == "reply", TicketEvent.created_at >= start
            )
        ):
            replies[uid] = replies.get(uid, 0) + 1
        for uid in db.scalars(
            select(ChatMessage.author_id).where(
                ChatMessage.org_id == org.id,
                ChatMessage.sender == "agent",
                ChatMessage.author_id.in_(ids),
                ChatMessage.created_at >= start,
            )
        ):
            replies[uid] = replies.get(uid, 0) + 1
    return [
        {
            "id": u.id,
            "name": u.name or u.email,
            "role": u.role,
            "status": u.agent_status,
            "online": online(u),
            "state": state(u, load.get(u.id, 0), capacity),
            "handling": load.get(u.id, 0),
            "capacity": capacity,
            "replies_today": replies.get(u.id, 0),
            "last_seen_at": _aware(u.last_seen_at).isoformat() if u.last_seen_at else None,
        }
        for u in people
    ]
