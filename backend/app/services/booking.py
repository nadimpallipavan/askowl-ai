"""Online booking: services, weekly opening hours, free times, appointments, and a calendar feed.

One appointment at a time per business (like a single chair or room). Free times are worked out in
the business's own time zone and stored in UTC. A time is offered only if it is inside opening hours,
at least `booking_min_notice_hours` from now, within `booking_days_ahead`, and doesn't overlap an
existing booking. Booking re-checks all of this, under a lock, so two people can't take the same time.
"""

import hashlib
import hmac
import json
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core import config
from app.db.models import Appointment, Organization, Service, User

STEP_MINUTES = 30  # a free time starts every half hour
DEFAULT_HOURS = [{"day": d, "start": "09:00", "end": "17:00"} for d in range(5)]  # Mon-Fri 9-5
DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
_HHMM = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# Customer messages that mean "I want to book". Cancelling or changing goes to the team instead.
_BOOK = re.compile(
    r"\b(book|booking|appointment|appt|reserve|reservation|schedule (a|an|my|me)|make an? (visit|time)"
    r"|(free|open|available) (slots?|times?|appointments?)|availability|when can i come"
    r"|can i come (in|by|over)|fit me in|get an? (appointment|slot|time)"
    # Spanish: "hacer una cita", "reservar", "agendar", "turno", "horarios disponibles"
    r"|(hacer|sacar|pedir|programar|agendar) (una )?cita|reserv(ar|o|a)|reservación|reservacion|agendar"
    r"|turno|horarios? disponibles?|¿?cuándo puedo ir)\b",
    re.I,
)
_CHANGE = re.compile(r"\b(cancel|reschedul\w*|change|move|postpone|cancelar|cambiar|mover|posponer)\b", re.I)


class BookingError(Exception):
    """A rule was broken; the message is safe to show."""


def _now() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------- settings


def zone(org: Organization) -> ZoneInfo:
    try:
        return ZoneInfo(org.timezone or "America/New_York")
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("America/New_York")


def valid_timezone(name: str) -> bool:
    return name in available_timezones()


def hours(org: Organization) -> list[dict]:
    try:
        data = json.loads(org.booking_hours) if org.booking_hours else DEFAULT_HOURS
    except ValueError:
        data = DEFAULT_HOURS
    return [h for h in data if isinstance(h, dict)]


def clean_hours(rows: list[dict]) -> list[dict]:
    out = []
    for r in rows:
        day, start, end = r.get("day"), str(r.get("start", "")), str(r.get("end", ""))
        if not isinstance(day, int) or not 0 <= day <= 6 or not _HHMM.match(start) or not _HHMM.match(end):
            raise BookingError("Opening hours need a day and times like 09:00 and 17:00.")
        if end <= start:
            raise BookingError(f"On {DAY_NAMES[day]}, closing time must be after opening time.")
        out.append({"day": day, "start": start, "end": end})
    return sorted(out, key=lambda h: (h["day"], h["start"]))


def settings(org: Organization) -> dict:
    return {
        "enabled": bool(org.booking_enabled),
        "timezone": org.timezone or "America/New_York",
        "min_notice_hours": org.booking_min_notice_hours,
        "days_ahead": org.booking_days_ahead,
        "hours": hours(org),
        "reminders": bool(org.booking_reminders),
    }


def services(db: Session, org: Organization, active_only: bool = False) -> list[Service]:
    q = select(Service).where(Service.org_id == org.id)
    if active_only:
        q = q.where(Service.active.is_(True))
    return list(db.scalars(q.order_by(Service.name)))


def service_dict(s: Service) -> dict:
    return {"id": s.id, "name": s.name, "duration_minutes": s.duration_minutes, "price": s.price, "active": s.active}


def is_open(db: Session, org: Organization) -> bool:
    """Booking is on and there's at least one service to book."""
    return bool(org.booking_enabled) and bool(services(db, org, active_only=True))


# Common misspellings: "boking", "bookng", "apointment", "appoinment"…
_BOOK_TYPO = re.compile(
    r"\b(bo{1,2}k{1,2}i?n?g|ap{1,2}oi?n?t{1,2}m?e?n?t?\w*|ap{1,2}oint\w*|ap{1,2}oinme?n?t\w*)\b", re.I
)
# A short reply that names a day or time ("saturday", "tomorrow at 3pm", "el lunes por la mañana")
_WHEN = re.compile(
    r"\b(today|tonight|tomorrow|this week|next week|weekend|morning|afternoon|evening"
    r"|mon(day)?|tues?(day)?|wed(nesday)?|thu(rs)?(day)?|fri(day)?|sat(urday)?|sun(day)?"
    r"|\d{1,2}(:\d{2})?\s*(am|pm|a\.m\.|p\.m\.)"
    r"|hoy|mañana|lunes|martes|miércoles|miercoles|jueves|viernes|sábado|sabado|domingo|tarde|noche)\b",
    re.I,
)
_BOOKISH = re.compile(
    r"\b(book\w*|appointment|time|day|available|availability|schedule|cita|horario|reserv\w*)\b", re.I
)


# Booking something no small business here takes bookings for ("book a flight to Miami"): not a booking
_ELSEWHERE = re.compile(
    r"\b(flights?|plane|airlines?|airport|hotels?|motel|airbnb|trains?|bus tickets?|taxi|cab|uber|lyft|"
    r"rental car|car rental|concert|movies?|cinema|cruise|vacation|vuelos?|avi[oó]n|hotel(es)?)\b",
    re.I,
)


# Asking ABOUT booking, not to book: "can customers book appointments?", "can it book on the phone?"
_ABOUT_FEATURE = re.compile(
    r"\b(can|do|does|will|could|would)\s+(my\s+|your\s+|the\s+)?(customers?|clients?|patients?|guests?|people|users?|"
    r"callers?|visitors?|it|askowl|the (bot|assistant|chat|ai))\b",
    re.I,
)


def wants_booking(message: str) -> bool:
    if _CHANGE.search(message) or _ELSEWHERE.search(message) or _ABOUT_FEATURE.search(message):
        return False
    return bool(_BOOK.search(message) or _BOOK_TYPO.search(message))


_YES = re.compile(
    r"^\s*(yes|yeah|yep|yup|sure|ok|okay|please|yes please|sounds good|let'?s do it|s[ií]|claro|vale|por favor)"
    r"[\s!.,]*(please|thanks|thank you|por favor)?[\s!.]*$",
    re.I,
)
_ABOUT_BOOKING = re.compile(r"\b(book\w*|appointment|reserv\w*|cita|turno|visit)\b", re.I)


def change_request(message: str) -> bool:
    """"Cancel my booking", "can I reschedule my appointment?" (the team or the link in their email handles it)."""
    return bool(_CHANGE.search(message)) and bool(_ABOUT_BOOKING.search(message) or _BOOK_TYPO.search(message))


def yes_to_booking(message: str, last_reply: str) -> bool:
    """A plain "yes" right after AskOwl offered to book ("Would you like to book one?")."""
    return bool(_YES.match(message)) and bool(_ABOUT_BOOKING.search(last_reply or ""))


def day_reply(message: str, last_reply: str) -> bool:
    """The customer answers a day or time ("saturday") right after a booking-related reply."""
    return len(message.split()) <= 8 and bool(_WHEN.search(message)) and bool(_BOOKISH.search(last_reply or ""))


# ---------------------------------------------------------------- free times


@dataclass
class Slot:
    start: datetime  # UTC
    end: datetime


def _booked(db: Session, org: Organization, start: datetime, end: datetime) -> list[Appointment]:
    return list(
        db.scalars(
            select(Appointment).where(
                Appointment.org_id == org.id,
                Appointment.status == "booked",
                Appointment.start_at < end,
                Appointment.end_at > start,
            )
        )
    )


def free_slots(db: Session, org: Organization, service: Service, day: date) -> list[Slot]:
    tz, now = zone(org), _now()
    earliest = now + timedelta(hours=org.booking_min_notice_hours or 0)
    last_day = (now.astimezone(tz) + timedelta(days=org.booking_days_ahead or 0)).date()
    if day < now.astimezone(tz).date() or day > last_day:
        return []
    length = timedelta(minutes=service.duration_minutes)
    windows = [h for h in hours(org) if h["day"] == day.weekday()]
    day_start = datetime.combine(day, time(0), tz).astimezone(UTC)
    taken = _booked(db, org, day_start - timedelta(days=1), day_start + timedelta(days=2))
    slots = []
    for w in windows:
        cur = datetime.combine(day, time.fromisoformat(w["start"]), tz)
        close = datetime.combine(day, time.fromisoformat(w["end"]), tz)
        while cur + length <= close:
            s, e = cur.astimezone(UTC), (cur + length).astimezone(UTC)
            if s >= earliest and not any(a.start_at < e and a.end_at > s for a in taken):
                slots.append(Slot(s, e))
            cur += timedelta(minutes=STEP_MINUTES)
    return slots


def _label_time(dt: datetime, tz: ZoneInfo) -> str:
    return dt.astimezone(tz).strftime("%I:%M %p").lstrip("0")


def _label_day(d: date) -> str:
    return f"{DAY_NAMES[d.weekday()][:3]} {d.strftime('%b')} {d.day}"


def availability(
    db: Session, org: Organization, service: Service, start: date, days: int = 7, lang: str = "en"
) -> list[dict]:
    from app.services import i18n

    tz = zone(org)
    out = []
    for i in range(days):
        d = start + timedelta(days=i)
        slots = free_slots(db, org, service, d)
        out.append(
            {
                "date": d.isoformat(),
                "label": i18n.day_label(d, lang),
                "slots": [{"start": s.start.isoformat(), "label": i18n.time_label(s.start, tz, lang)} for s in slots],
            }
        )
    return out


def today(org: Organization) -> date:
    return _now().astimezone(zone(org)).date()


# ---------------------------------------------------------------- booking


def _clean_contact(contact: str) -> str:
    contact = contact.strip()[:200]
    digits = re.sub(r"\D", "", contact)
    phone_ok = 7 <= len(digits) <= 15 and re.fullmatch(r"[+\d\s().-]+", contact) is not None
    if not (_EMAIL.match(contact) or phone_ok):
        raise BookingError("Please enter an email address or a phone number.")
    return contact


def _lock(db: Session, org: Organization) -> None:
    """One booking at a time per business, even with several server processes."""
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": 913_000_000 + org.id})


def book(
    db: Session,
    org: Organization,
    service_id: int,
    start: datetime,
    name: str,
    contact: str,
    note: str = "",
    channel: str = "web",
    by: User | None = None,
    check_hours: bool = True,
    lang: str = "en",
) -> Appointment:
    service = db.get(Service, service_id)
    if not service or service.org_id != org.id or not service.active:
        raise BookingError("That service isn't available. Please choose another.")
    name = " ".join(name.split())[:100]
    if not name:
        raise BookingError("Please enter a name for the booking.")
    contact = _clean_contact(contact)
    start = start.astimezone(UTC) if start.tzinfo else start.replace(tzinfo=UTC)
    end = start + timedelta(minutes=service.duration_minutes)

    if start < _now():
        raise BookingError("That time has already passed. Please pick a time in the future.")

    _lock(db, org)
    if check_hours:
        offered = {s.start for s in free_slots(db, org, service, start.astimezone(zone(org)).date())}
        if start not in offered:
            raise BookingError("Sorry, that time was just taken or isn't available. Please pick another time.")
    elif _booked(db, org, start, end):
        raise BookingError("Another appointment is already booked at that time.")

    appt = Appointment(
        org_id=org.id,
        service_id=service.id,
        service_name=service.name,
        start_at=start,
        end_at=end,
        customer_name=name,
        customer_contact=contact,
        note=note.strip()[:1000],
        channel=channel,
        created_by_id=by.id if by else None,
        lang=lang if lang in ("en", "es") else "en",
    )
    db.add(appt)
    db.commit()
    db.refresh(appt)
    from app.services import notifications

    notifications.dispatch_booking(appt.id)
    _webhook(db, appt, org, "appointment.booked")
    from app.services import push

    push.booking(db, appt, when_text(appt, org))
    return appt


def _webhook(db: Session, appt: Appointment, org: Organization, event: str) -> None:
    from app.services import webhooks

    webhooks.emit(db, org.id, event, webhooks.appointment_data(appt, org))


def cancel(db: Session, org: Organization, appt_id: int) -> Appointment:
    appt = db.get(Appointment, appt_id)
    if not appt or appt.org_id != org.id:
        raise LookupError
    was_booked = appt.status == "booked"
    appt.status = "cancelled"
    db.commit()
    if was_booked:
        _webhook(db, appt, org, "appointment.cancelled")
    return appt


def appointment_dict(a: Appointment, tz: ZoneInfo) -> dict:
    local = a.start_at.astimezone(tz)
    return {
        "id": a.id,
        "service": a.service_name,
        "start": a.start_at.isoformat(),
        "end": a.end_at.isoformat(),
        "when": f"{_label_day(local.date())}, {_label_time(a.start_at, tz)}",
        "customer_name": a.customer_name,
        "customer_contact": a.customer_contact,
        "note": a.note,
        "status": a.status,
        "channel": a.channel,
    }


def list_appointments(db: Session, org: Organization, scope: str = "upcoming") -> list[dict]:
    q = select(Appointment).where(Appointment.org_id == org.id)
    now = _now()
    if scope == "upcoming":
        q = q.where(Appointment.status == "booked", Appointment.end_at >= now).order_by(Appointment.start_at)
    elif scope == "past":
        q = q.where(Appointment.status == "booked", Appointment.end_at < now).order_by(Appointment.start_at.desc())
    else:
        q = q.where(Appointment.status == "cancelled").order_by(Appointment.start_at.desc())
    tz = zone(org)
    return [appointment_dict(a, tz) for a in db.scalars(q.limit(300))]


def when_text(a: Appointment, org: Organization, lang: str = "en") -> str:
    from app.services import i18n

    return i18n.when(a.start_at, zone(org), lang)


def is_email(contact: str) -> bool:
    return bool(_EMAIL.match(contact or ""))


# ---------------------------------------------------------------- calendar feed (.ics)


def calendar_token(db: Session, org: Organization, renew: bool = False) -> str:
    if renew or not org.calendar_token:
        org.calendar_token = secrets.token_urlsafe(24)
        db.commit()
    return org.calendar_token


def calendar_url(org: Organization) -> str:
    return f"{config.PUBLIC_BASE_URL.rstrip('/')}/api/public/calendar/{org.calendar_token}.ics"


def find_by_calendar_token(db: Session, token: str) -> Organization | None:
    if not token or len(token) > 64:
        return None
    org = db.scalar(select(Organization).where(Organization.calendar_token == token))
    if org and hmac.compare_digest(org.calendar_token, token):
        return org
    return None


def _ics_text(value: str) -> str:
    return value.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\r", "").replace("\n", "\\n")


def _fold(line: str) -> str:
    """RFC 5545: lines longer than 75 bytes continue on the next line, starting with a space."""
    out, cur = [], b""
    for ch in line:
        b = ch.encode()
        if len(cur) + len(b) > 73:
            out.append(cur.decode())
            cur = b""
        cur += b
    out.append(cur.decode())
    return "\r\n ".join(out)


def ics(db: Session, org: Organization) -> str:
    since = _now() - timedelta(days=60)
    rows = db.scalars(
        select(Appointment)
        .where(Appointment.org_id == org.id, Appointment.end_at >= since)
        .order_by(Appointment.start_at)
    ).all()
    host = config.PUBLIC_BASE_URL.split("//")[-1].split("/")[0] or "askowl"
    stamp = _now().strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        f"PRODID:-//{config.BRAND_NAME}//Bookings//EN",
        "CALSCALE:GREGORIAN",
        f"X-WR-CALNAME:{_ics_text(org.name)} bookings",
        "REFRESH-INTERVAL;VALUE=DURATION:PT15M",
    ]
    for a in rows:
        uid = hashlib.sha256(f"{org.id}:{a.id}".encode()).hexdigest()[:24]
        desc = f"{a.customer_name}\n{a.customer_contact}" + (f"\n{a.note}" if a.note else "")
        lines += [
            "BEGIN:VEVENT",
            f"UID:{uid}@{host}",
            f"DTSTAMP:{stamp}",
            f"DTSTART:{a.start_at.astimezone(UTC).strftime('%Y%m%dT%H%M%SZ')}",
            f"DTEND:{a.end_at.astimezone(UTC).strftime('%Y%m%dT%H%M%SZ')}",
            f"SUMMARY:{_ics_text(f'{a.service_name}: {a.customer_name}')}",
            f"DESCRIPTION:{_ics_text(desc)}",
            f"STATUS:{'CANCELLED' if a.status == 'cancelled' else 'CONFIRMED'}",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(_fold(line) for line in lines) + "\r\n"


# ---------------- The customer changes or cancels their own booking ----------------
def manage_key(appt_id: int) -> str:
    """Secret code in the customer's "Change or cancel" link (only they get it, by email)."""
    import hashlib
    import hmac

    from app.core import config

    return hmac.new(config.SECRET_KEY.encode(), f"manage-booking:{appt_id}".encode(), hashlib.sha256).hexdigest()[:32]


def manage_url(appt: Appointment) -> str:
    from app.core import config

    return f"{config.PUBLIC_BASE_URL.rstrip('/')}/book/?a={appt.id}&k={manage_key(appt.id)}"


def for_customer(db: Session, appt_id: int, key: str) -> tuple[Appointment, Organization]:
    import hmac

    appt = db.get(Appointment, appt_id)
    if not appt or not hmac.compare_digest(key or "", manage_key(appt_id)):
        raise LookupError
    return appt, db.get(Organization, appt.org_id)


def can_change(appt: Appointment) -> bool:
    """Customers can change or cancel until an hour before."""
    start = appt.start_at if appt.start_at.tzinfo else appt.start_at.replace(tzinfo=UTC)
    return appt.status == "booked" and start - _now() > timedelta(hours=1)


def customer_cancel(db: Session, appt: Appointment, org: Organization) -> Appointment:
    if not can_change(appt):
        raise BookingError("This booking can't be cancelled online any more. Please call the business.")
    cancel(db, org, appt.id)
    from app.services import notifications

    notifications.dispatch_booking_change(appt.id, "cancelled")
    return appt


def reschedule(db: Session, appt: Appointment, org: Organization, start: datetime) -> Appointment:
    if not can_change(appt):
        raise BookingError("This booking can't be changed online any more. Please call the business.")
    service = db.get(Service, appt.service_id) if appt.service_id else None
    if not service or not service.active:
        raise BookingError("This service can't be booked online any more. Please call the business.")
    start = start.astimezone(UTC) if start.tzinfo else start.replace(tzinfo=UTC)
    if start < _now():
        raise BookingError("That time has already passed. Please pick a time in the future.")
    _lock(db, org)
    offered = {s.start for s in free_slots(db, org, service, start.astimezone(zone(org)).date())}
    if start not in offered:
        raise BookingError("Sorry, that time was just taken or isn't available. Please pick another time.")
    appt.start_at, appt.end_at = start, start + timedelta(minutes=service.duration_minutes)
    appt.reminder_sent_at = None  # a new day-before reminder for the new time
    db.commit()
    _webhook(db, appt, org, "appointment.rescheduled")
    from app.services import notifications

    notifications.dispatch_booking_change(appt.id, "moved")
    notifications.dispatch_booking(appt.id, team=False)  # a fresh confirmation for the customer
    return appt
