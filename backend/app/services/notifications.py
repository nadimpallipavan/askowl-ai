"""Email the team when a question needs a person (a handoff from the website chat or the phone).

Runs in a small background thread pool so the caller or website visitor never waits for email.
Each business gets at most HANDOFF_ALERTS_PER_HOUR alert emails an hour, to protect the email
service's daily limit if a lot of questions arrive at once.
"""

import logging
from concurrent.futures import ThreadPoolExecutor
from html import escape

from sqlalchemy import select

from app.core import config
from app.core.ratelimit import Limiter
from app.db import session
from app.db.models import Organization, Ticket, User
from app.services import email

log = logging.getLogger(__name__)
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="askowl-notify")
alerts_per_org = Limiter(config.HANDOFF_ALERTS_PER_HOUR, 60 * 60)

CHANNEL = {"web": "the website chat", "voice": "a phone call"}


def dispatch(ticket_id: int) -> None:
    """Queue a handoff alert. Never raises; email problems must not break answering."""
    if not email.enabled():
        return
    try:
        _pool.submit(send_handoff_alert, ticket_id)
    except RuntimeError:  # pool shut down (app stopping)
        pass


def send_handoff_alert(ticket_id: int) -> int:
    """Email everyone on the team who wants alerts. Returns how many emails were sent."""
    sent = 0
    try:
        with session.SessionLocal() as db:
            t = db.get(Ticket, ticket_id)
            if not t or t.status != "handoff":
                return 0
            org = db.get(Organization, t.org_id)
            people = db.scalars(select(User).where(User.org_id == t.org_id, User.notify_handoffs.is_(True))).all()
            if not org or not people or not alerts_per_org.allow(str(org.id)):
                return 0
            link = config.app_url("tickets")
            where = CHANNEL.get(t.channel, t.channel)
            who = f" from {t.caller}" if t.caller else ""
            subject = f"[{org.name}] A customer needs a person: “{' '.join(t.question.split())[:70]}”"
            text = (
                f"A question came in{who} through {where} that the assistant couldn't answer.\n\n"
                f"Question: {t.question}\n\nTicket #{t.id}. Open it to reply, assign it or add notes:\n{link}\n\n"
                "Website visitors may also leave an email or phone number on the ticket.\n"
                f"You get these emails because alerts are on in My account on {config.BRAND_NAME}.\n"
            )
            html = email.button_message(
                heading=f"{org.name}: a customer needs a person",
                lines=[
                    f"A question came in{escape(who)} through {escape(where)} that the assistant couldn't answer:",
                    f"<i>“{escape(t.question)}”</i>",
                    f"Ticket <b>#{t.id}</b>. Website visitors may also leave an email or phone number on it.",
                ],
                button="Open tickets",
                link=link,
                footer=f"You get these emails because alerts are on in My account on {config.BRAND_NAME}.",
            )
            for person in people:
                try:
                    email.send(person.email, subject, text, html)
                    sent += 1
                except email.EmailError as e:
                    log.warning("handoff alert to user %s failed: %s", person.id, e)
    except Exception:  # noqa: BLE001 - background job: log, never crash
        log.exception("handoff alert for ticket %s failed", ticket_id)
    return sent


booking_alerts_per_org = Limiter(60, 60 * 60)  # team emails about new bookings; customers always get theirs


def dispatch_booking(appointment_id: int) -> None:
    """Queue the booking emails. Never raises."""
    if not email.enabled():
        return
    try:
        _pool.submit(send_booking_emails, appointment_id)
    except RuntimeError:
        pass


def send_booking_emails(appointment_id: int) -> int:
    """Confirmation to the customer (if they gave an email) and an alert to the team. Returns emails sent."""
    from app.db.models import Appointment
    from app.services import booking

    sent = 0
    try:
        with session.SessionLocal() as db:
            a = db.get(Appointment, appointment_id)
            org = db.get(Organization, a.org_id) if a else None
            if not a or not org or a.status != "booked":
                return 0
            when = booking.when_text(a, org)
            tz_name = org.timezone or "America/New_York"
            if booking.is_email(a.customer_contact):
                from app.services import i18n

                lang = a.lang or "en"  # the customer's language; the team's alert below stays in English
                c_when, svc = booking.when_text(a, org, lang), i18n.business_text(a.service_name, lang)
                v = {"service": svc, "business": org.name, "when": c_when, "name": a.customer_name, "tz": tz_name}
                subject = i18n.t(lang, "email_subject", **v)
                text = i18n.t(lang, "email_text", **v)
                ev = {k: escape(str(x)) for k, x in v.items()}
                html = email.button_message(
                    heading=i18n.t(lang, "email_heading", **v),
                    lines=[
                        i18n.t(lang, "email_hi", **ev),
                        f"<b>{ev['service']}</b><br>{ev['when']} ({ev['tz']})",
                        i18n.t(lang, "email_change", **ev),
                    ],
                    button=i18n.t(lang, "email_button", **v),
                    link=config.PUBLIC_BASE_URL,
                    footer=i18n.t(lang, "email_footer", **v),
                )
                try:
                    email.send(a.customer_contact, subject, text, html)
                    sent += 1
                except email.EmailError as e:
                    log.warning("booking confirmation %s failed: %s", a.id, e)

            people = db.scalars(select(User).where(User.org_id == org.id, User.notify_handoffs.is_(True))).all()
            if people and booking_alerts_per_org.allow(str(org.id)):
                subject = f"[{org.name}] New booking: {a.service_name}, {when}"
                link = config.app_url("appointments")
                text = (
                    f"New booking through {'the website chat' if a.channel == 'web' else 'your team'}:\n\n"
                    f"{a.service_name}\n{when} ({tz_name})\n{a.customer_name}, {a.customer_contact}\n\n"
                    f"See all appointments: {link}\n"
                )
                html = email.button_message(
                    heading=f"{org.name}: new booking",
                    lines=[
                        f"<b>{escape(a.service_name)}</b><br>{escape(when)} ({escape(tz_name)})",
                        f"{escape(a.customer_name)}, {escape(a.customer_contact)}",
                    ],
                    button="Open appointments",
                    link=link,
                    footer=f"You get these emails because alerts are on in My account on {config.BRAND_NAME}.",
                )
                for person in people:
                    try:
                        email.send(person.email, subject, text, html)
                        sent += 1
                    except email.EmailError as e:
                        log.warning("booking alert to user %s failed: %s", person.id, e)
    except Exception:  # noqa: BLE001 - background job
        log.exception("booking emails for appointment %s failed", appointment_id)
    return sent
