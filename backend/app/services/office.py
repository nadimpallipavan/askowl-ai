"""Office hours: is the business open right now, and what customers are told when it isn't.

The business sets its weekly hours, days it's closed (holidays), an optional message of its own, and an
optional number for urgent calls after hours. Then:
- "Are you open now?" / "¿Están abiertos?" gets a live answer ("Yes, we're open until 5:00 PM").
- Calls after hours hear that the office is closed and when it opens. Questions for a person go to the
  after-hours number if there is one; otherwise the caller is told when the team will call back.
- Website chats after hours show a notice, and handoffs say when the team will reply.
- Tickets made after hours are tagged, so the team sees what came in overnight.

Off until the business turns it on, so nothing changes for businesses that don't use it.
"""

import json
import re
from datetime import UTC, date, datetime, timedelta

from app.db.models import Organization
from app.services import booking, i18n

MAX_CLOSED = 60


class OfficeError(ValueError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------- settings
def hours(org: Organization) -> list[dict]:
    try:
        data = json.loads(org.office_hours) if org.office_hours else booking.DEFAULT_HOURS
    except ValueError:
        data = booking.DEFAULT_HOURS
    return [h for h in data if isinstance(h, dict)]


def closed_days(org: Organization) -> list[dict]:
    try:
        data = json.loads(org.office_closed or "[]")
    except ValueError:
        data = []
    return [c for c in data if isinstance(c, dict) and c.get("from")]


def clean_closed(rows: list[dict]) -> list[dict]:
    out = []
    for r in rows[:MAX_CLOSED]:
        try:
            start = date.fromisoformat(str(r.get("from", "")))
            end = date.fromisoformat(str(r.get("to") or r.get("from")))
        except ValueError as e:
            raise OfficeError("Closed days need dates like 2026-12-25.") from e
        if end < start:
            raise OfficeError("A closed period can't end before it starts.")
        if (end - start).days > 366:
            raise OfficeError("A closed period can be at most a year long.")
        out.append({"from": start.isoformat(), "to": end.isoformat(), "note": str(r.get("note") or "")[:80].strip()})
    return sorted(out, key=lambda c: c["from"])


def clean_number(number: str) -> str:
    number = (number or "").strip()
    if number and not re.fullmatch(r"\+?[\d\s().-]{7,25}", number):
        raise OfficeError("Enter the after-hours number like +1 555 010 0100, or leave it empty.")
    return number


# ---------------------------------------------------------------- open or closed
def _closure(org: Organization, day: date) -> dict | None:
    for c in closed_days(org):
        if c["from"] <= day.isoformat() <= c["to"]:
            return c
    return None


def _ranges(org: Organization, day: date) -> list[tuple[str, str]]:
    if _closure(org, day):
        return []
    return sorted((h["start"], h["end"]) for h in hours(org) if h.get("day") == day.weekday())


def status(org: Organization, now: datetime | None = None) -> dict:
    """{"enabled", "open", "closes_at", "opens_at", "closure"} in the business's time zone."""
    if not org.office_hours_enabled:
        return {"enabled": False, "open": True, "closes_at": None, "opens_at": None, "closure": None}
    tz = booking.zone(org)
    local = (now or _now()).astimezone(tz)
    hhmm = local.strftime("%H:%M")
    for start, end in _ranges(org, local.date()):
        if start <= hhmm < end:
            closes = datetime.combine(local.date(), datetime.strptime(end, "%H:%M").time(), tz)
            return {"enabled": True, "open": True, "closes_at": closes, "opens_at": None, "closure": None}
    opens = None
    for offset in range(0, 400):  # the next opening, past any holidays
        day = local.date() + timedelta(days=offset)
        for start, _ in _ranges(org, day):
            at = datetime.combine(day, datetime.strptime(start, "%H:%M").time(), tz)
            if at > local:
                opens = at
                break
        if opens:
            break
    return {
        "enabled": True,
        "open": False,
        "closes_at": None,
        "opens_at": opens,
        "closure": _closure(org, local.date()),
    }


def is_closed(org: Organization, now: datetime | None = None) -> bool:
    return not status(org, now)["open"]


def when_text(at: datetime | None, lang: str = "en", now: datetime | None = None) -> str:
    """'today at 9:00 AM', 'tomorrow at 9:00 AM', 'on Monday at 9:00 AM', 'on Monday, January 5 at 9:00 AM'."""
    if at is None:
        return i18n.t(lang, "hours_soon")
    tz = at.tzinfo
    local_now = (now or _now()).astimezone(tz)
    days = (at.date() - local_now.date()).days
    time_label = i18n.time_label(at, tz, lang)
    day_names, months = i18n.t(lang, "days"), i18n.t(lang, "months")
    if days == 0:
        return i18n.t(lang, "hours_today", time=time_label)
    if days == 1:
        return i18n.t(lang, "hours_tomorrow", time=time_label)
    if days < 7:
        return i18n.t(lang, "hours_weekday", day=day_names[at.weekday()], time=time_label)
    return i18n.t(
        lang, "hours_date", day=day_names[at.weekday()], month=months[at.month - 1], date=at.day, time=time_label
    )


def closed_message(org: Organization, lang: str = "en", now: datetime | None = None) -> str:
    """What customers are told while the business is closed ('' while it's open)."""
    s = status(org, now)
    if s["open"]:
        return ""
    if (org.office_message or "").strip():
        return i18n.business_text(org.office_message.strip(), lang)
    back = when_text(s["opens_at"], lang, now)
    if s["closure"] and s["closure"].get("note"):
        note = i18n.business_text(s["closure"]["note"], lang)
        return i18n.t(lang, "hours_closed_for", note=note, when=back)
    return i18n.t(lang, "hours_closed", when=back)


def team_back(org: Organization, lang: str = "en", now: datetime | None = None) -> str:
    """'Our team is away right now and will get back to you on Monday at 9:00 AM.'"""
    s = status(org, now)
    return i18n.t(lang, "hours_team_back", when=when_text(s["opens_at"], lang, now))


def transfer_number(org: Organization, now: datetime | None = None) -> str:
    """Where calls for a person go: the usual number while open, the after-hours number (or none) when closed."""
    if is_closed(org, now):
        return (org.office_after_hours_number or "").strip()
    return (org.handoff_number or "").strip()


# ---------------------------------------------------------------- "are you open now?"
_FILLER = r"(hi |hello |hey |hola |excuse me |quick question |so )*"
_OPEN_EN = re.compile(
    _FILLER + r"("
    r"(are|r) (you|u|you guys|y'?all) (still |currently )?(open|closed)"
    r"( now| right now| today| tonight| at the moment| yet)?"
    r"|is (the |your )?(office|store|shop|clinic|restaurant|place|business|front desk) (still |currently )?"
    r"(open|closed)( now| right now| today)?"
    r"|(open|closed) (right )?now|still open"
    r"|(what time|when) do you (close|open)( today| tonight| now)?"
    r")( please)?",
    re.I,
)
_OPEN_ES = re.compile(
    _FILLER + r"("
    r"(est[aá]n|est[aá]) (abiertos?|cerrados?)( ahora| hoy| todav[ií]a| en este momento)?"
    r"|(abren|cierran) hoy|siguen abiertos"
    r"|(a qu[eé] hora|cu[aá]ndo) (cierran|abren)( hoy)?"
    r")( por favor)?",
    re.I,
)


def asks_if_open(question: str) -> bool:
    q = re.sub(r"[¿?¡!.,]", " ", (question or "").lower())
    q = " ".join(q.split())
    return bool(_OPEN_EN.fullmatch(q) or _OPEN_ES.fullmatch(q))


def open_answer(org: Organization, lang: str = "en", now: datetime | None = None) -> str:
    s = status(org, now)
    if s["open"]:
        return i18n.t(lang, "hours_open_until", time=i18n.time_label(s["closes_at"], s["closes_at"].tzinfo, lang))
    return closed_message(org, lang, now)


def settings(org: Organization, now: datetime | None = None) -> dict:
    s = status(org, now)
    return {
        "enabled": bool(org.office_hours_enabled),
        "timezone": org.timezone or "America/New_York",
        "hours": hours(org),
        "closed": closed_days(org),
        "message": org.office_message or "",
        "after_hours_number": org.office_after_hours_number or "",
        "now": {
            "open": s["open"],
            "text": (
                "" if not s["enabled"] else open_answer(org, "en", now) if s["open"] else closed_message(org, "en", now)
            ),
        },
    }
