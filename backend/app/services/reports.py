"""Reports: how AskOwl and the team did over a period, in the business's own time zone.

Counts questions (answered by AI vs passed to the team), chats, calls, bookings, how fast the team first replied,
late replies, customer ratings, the busiest hours, each person's numbers, and the questions most often passed to
the team (what to add to the documents next).
"""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Appointment, Chat, ChatMessage, Organization, Ticket, TicketEvent, User, VoiceCall


def zone(org: Organization):
    try:
        return ZoneInfo(org.timezone or "America/New_York")
    except Exception:  # noqa: BLE001 - a bad zone name falls back to UTC
        return UTC


def _aware(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def period(org: Organization, days: int, end_local_date=None) -> tuple[datetime, datetime, list[str]]:
    """Start and end (UTC) of the last `days` local days ending today (or ending on end_local_date)."""
    tz = zone(org)
    end_day = end_local_date or datetime.now(tz).date()
    start_day = end_day - timedelta(days=days - 1)
    start = datetime(start_day.year, start_day.month, start_day.day, tzinfo=tz).astimezone(UTC)
    end = datetime(end_day.year, end_day.month, end_day.day, tzinfo=tz).astimezone(UTC) + timedelta(days=1)
    labels = [(start_day + timedelta(days=i)).isoformat() for i in range(days)]
    return start, end, labels


def build(db: Session, org: Organization, days: int = 30, end_local_date=None) -> dict:
    tz = zone(org)
    start, end, labels = period(org, days, end_local_date)
    tickets = db.scalars(
        select(Ticket).where(
            Ticket.org_id == org.id, Ticket.channel != "playground", Ticket.created_at >= start, Ticket.created_at < end
        )
    ).all()
    per_day = {d: {"ai": 0, "team": 0} for d in labels}
    hours = [0] * 24
    for t in tickets:
        local = _aware(t.created_at).astimezone(tz)
        key = local.date().isoformat()
        if key in per_day:
            per_day[key]["ai" if t.status == "ai_resolved" else "team"] += 1
        hours[local.hour] += 1
    ai = sum(1 for t in tickets if t.status == "ai_resolved")
    team = len(tickets) - ai

    chats = db.scalars(
        select(Chat.id).where(Chat.org_id == org.id, Chat.created_at >= start, Chat.created_at < end)
    ).all()
    calls = db.scalars(
        select(VoiceCall).where(
            VoiceCall.org_id == org.id,
            VoiceCall.started_at >= start,
            VoiceCall.started_at < end,
            VoiceCall.provider != "test",
            VoiceCall.status != "spam",
        )
    ).all()
    bookings = db.scalars(
        select(Appointment).where(
            Appointment.org_id == org.id, Appointment.created_at >= start, Appointment.created_at < end
        )
    ).all()
    assigned = [t for t in tickets if t.assigned_to_id and t.assigned_at and t.first_reply_at]
    waits = [max(0.0, (_aware(t.first_reply_at) - _aware(t.assigned_at)).total_seconds()) for t in assigned]
    ratings = db.scalars(
        select(Chat).where(Chat.org_id == org.id, Chat.rating.isnot(None), Chat.rated_at >= start, Chat.rated_at < end)
    ).all()
    good = sum(1 for c in ratings if c.rating > 0)

    # Each person.
    people = db.scalars(select(User).where(User.org_id == org.id)).all()
    handled: dict[int, set] = {}
    for t in tickets:
        if t.assigned_to_id:
            handled.setdefault(t.assigned_to_id, set()).add(f"chat:{t.chat_id}" if t.chat_id else f"ticket:{t.id}")
    replies: dict[int, int] = {}
    for uid in db.scalars(
        select(TicketEvent.user_id)
        .join(Ticket, Ticket.id == TicketEvent.ticket_id)
        .where(
            Ticket.org_id == org.id,
            TicketEvent.kind == "reply",
            TicketEvent.created_at >= start,
            TicketEvent.created_at < end,
        )
    ):
        if uid:
            replies[uid] = replies.get(uid, 0) + 1
    for uid in db.scalars(
        select(ChatMessage.author_id).where(
            ChatMessage.org_id == org.id,
            ChatMessage.sender == "agent",
            ChatMessage.created_at >= start,
            ChatMessage.created_at < end,
        )
    ):
        if uid:
            replies[uid] = replies.get(uid, 0) + 1
    person_rows = []
    for u in people:
        mine = [t for t in assigned if t.assigned_to_id == u.id]
        rated = [c for c in ratings if c.rated_agent_id == u.id]
        row = {
            "id": u.id,
            "name": u.name or u.email,
            "handled": len(handled.get(u.id, ())),
            "replies": replies.get(u.id, 0),
            "first_reply_seconds": int(sum(_wait(t) for t in mine) / len(mine)) if mine else None,
            "late": sum(1 for t in tickets if t.assigned_to_id == u.id and t.late_at),
            "ratings": len(rated),
            "happy_percent": round(100 * sum(1 for c in rated if c.rating > 0) / len(rated)) if rated else None,
        }
        if row["handled"] or row["replies"] or row["ratings"]:
            person_rows.append(row)

    # What the team was asked most (candidates for the documents).
    from app.services.analytics import _key

    asked: dict[str, dict] = {}
    for t in tickets:
        if t.status == "ai_resolved":
            continue
        k = _key(t.question_en or t.question)
        if k:
            a = asked.setdefault(k, {"question": t.question_en or t.question, "count": 0})
            a["count"] += 1
    top = sorted(asked.values(), key=lambda a: -a["count"])[:5]

    return {
        "days": days,
        "from": labels[0],
        "to": labels[-1],
        "questions": len(tickets),
        "answered_by_ai": ai,
        "passed_to_team": team,
        "ai_rate": round(100 * ai / len(tickets)) if tickets else None,
        "chats": len(chats),
        "calls": len(calls),
        "call_minutes": round(sum(c.duration_seconds for c in calls) / 60),
        "bookings": sum(1 for b in bookings if b.status == "booked"),
        "cancelled": sum(1 for b in bookings if b.status == "cancelled"),
        "first_reply_seconds": int(sum(waits) / len(waits)) if waits else None,
        "late": sum(1 for t in tickets if t.late_at),
        "ratings": len(ratings),
        "happy_percent": round(100 * good / len(ratings)) if ratings else None,
        "by_day": [{"date": d, **per_day[d]} for d in labels],
        "by_hour": hours,
        "people": sorted(person_rows, key=lambda r: -r["handled"]),
        "top_team_questions": top,
    }


def _wait(t: Ticket) -> float:
    return max(0.0, (_aware(t.first_reply_at) - _aware(t.assigned_at)).total_seconds())
