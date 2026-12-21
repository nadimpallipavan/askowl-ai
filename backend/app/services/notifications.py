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
            q = select(User).where(User.org_id == t.org_id, User.notify_handoffs.is_(True))
            if t.assigned_to_id:  # given to someone: only they are told; a waiting customer: everyone is
                q = q.where(User.id == t.assigned_to_id)
            people = db.scalars(q).all()
            if not org or not people or not alerts_per_org.allow(str(org.id)):
                return 0
            link = config.app_url("inbox")
            where = CHANNEL.get(t.channel, t.channel)
            who = f" from {t.caller}" if t.caller else ""
            what = "A customer is yours" if t.assigned_to_id else "A customer needs a person"
            from app.services.rag import wants_human

            asked = wants_human(t.question) or wants_human(t.question_en or "")
            why = (
                f"A customer{who} asked to talk to a person through {where}."
                if asked
                else f"A question came in{who} through {where} that the assistant couldn't answer."
            )
            subject = f"[{org.name}] {what}: “{' '.join(t.question.split())[:70]}”"
            text = (
                f"{why}\n\n"
                f"Question: {t.question}\n\nTicket #{t.id}. Open the Inbox to reply, call back or add notes:\n"
                f"{link}\n\n"
                "Website visitors may also leave an email or phone number on the ticket.\n"
                f"You get these emails because alerts are on in My account on {config.BRAND_NAME}.\n"
            )
            html = email.button_message(
                heading=f"{org.name}: a customer needs a person",
                lines=[
                    escape(why[:-1]) + ":",
                    f"<i>“{escape(t.question)}”</i>",
                    f"Ticket <b>#{t.id}</b>. Website visitors may also leave an email or phone number on it.",
                ],
                button="Open the Inbox",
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


def dispatch_booking(appointment_id: int, team: bool = True) -> None:
    """Queue the booking emails. Never raises."""
    if not email.enabled():
        return
    try:
        _pool.submit(send_booking_emails, appointment_id, team)
    except RuntimeError:
        pass


def send_booking_emails(appointment_id: int, team: bool = True) -> int:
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
                link = booking.manage_url(a)
                v = {
                    "service": svc,
                    "business": org.name,
                    "when": c_when,
                    "name": a.customer_name,
                    "tz": tz_name,
                    "link": link,
                }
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
                    link=link,
                    footer=i18n.t(lang, "email_footer", **v),
                )
                try:
                    email.send(a.customer_contact, subject, text, html)
                    sent += 1
                except email.EmailError as e:
                    log.warning("booking confirmation %s failed: %s", a.id, e)

            people = db.scalars(select(User).where(User.org_id == org.id, User.notify_handoffs.is_(True))).all()
            if team and people and booking_alerts_per_org.allow(str(org.id)):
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


# ---------------- Emails to the customer who was passed to the team ----------------
# The confirmation is triggered by an anonymous website visitor typing an address, so it carries no text they
# wrote (nothing to abuse for spam) and each business sends at most CUSTOMER_ACKS_PER_HOUR an hour.
customer_acks_per_org = Limiter(30, 60 * 60)

CUSTOMER_TEXT = {
    "en": {
        "ack_subject": "We got your question: {org}",
        "ack_heading": "Thanks, we got your question",
        "ack_body": "The assistant on our website passed your question to our team. Someone will reply to this "
        "email address as soon as they can.",
        "ack_footer": "You're getting this because you left this email address in the chat on {org}'s website.",
        "reply_subject": "Re: your question to {org}",
        "reply_footer": "Just reply to this email if you need anything else.",
        "your_question": "Your question",
        "solved_subject": "Your question is taken care of: {org}",
        "solved_body": "Good news: our team has taken care of your question. If you need anything else, just reply "
        "to this email.",
    },
    "es": {
        "ack_subject": "Recibimos su pregunta: {org}",
        "ack_heading": "Gracias, recibimos su pregunta",
        "ack_body": "El asistente de nuestro sitio web pasó su pregunta a nuestro equipo. Alguien le responderá a "
        "este correo lo antes posible.",
        "ack_footer": "Recibe este correo porque dejó esta dirección en el chat del sitio web de {org}.",
        "reply_subject": "Re: su pregunta a {org}",
        "reply_footer": "Si necesita algo más, solo responda a este correo.",
        "your_question": "Su pregunta",
        "solved_subject": "Su pregunta está resuelta: {org}",
        "solved_body": "Buenas noticias: nuestro equipo resolvió su pregunta. Si necesita algo más, solo responda a "
        "este correo.",
    },
}


def _ct(t: Ticket, key: str, org: Organization) -> str:
    return CUSTOMER_TEXT.get(t.lang or "en", CUSTOMER_TEXT["en"])[key].format(org=org.name)


def is_email(contact: str) -> bool:
    import re

    return bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", (contact or "").strip()))


def dispatch_customer_ack(ticket_id: int) -> None:
    """Queue the "we got your question" email to the customer. Never raises."""
    if not email.enabled():
        return
    try:
        _pool.submit(send_customer_ack, ticket_id)
    except RuntimeError:
        pass


def send_customer_ack(ticket_id: int) -> int:
    try:
        with session.SessionLocal() as db:
            t = db.get(Ticket, ticket_id)
            org = db.get(Organization, t.org_id) if t else None
            if not t or not org or t.status != "handoff" or not is_email(t.contact):
                return 0
            if not customer_acks_per_org.allow(str(org.id)):
                return 0
            body, footer = _ct(t, "ack_body", org), _ct(t, "ack_footer", org)
            html = email.button_message(
                heading=_ct(t, "ack_heading", org), lines=[escape(body)], button="", link="", footer=footer
            )
            email.send(
                t.contact, _ct(t, "ack_subject", org), f"{body}\n\n{org.name}\n\n{footer}\n", html, from_name=org.name
            )
            return 1
    except email.EmailError as e:
        log.warning("customer confirmation for ticket %s failed: %s", ticket_id, e)
    except Exception:  # noqa: BLE001 - background job: log, never crash
        log.exception("customer confirmation for ticket %s failed", ticket_id)
    return 0


def send_customer_reply(org: Organization, t: Ticket, agent: User, body: str, solved: bool = False) -> None:
    """Email the team's answer (or a short "it's solved" note) to the customer. Replies go to the agent.
    Raises email.EmailError so the agent sees at once if it didn't go."""
    who = agent.name or agent.email
    text_body = _ct(t, "solved_body", org) if solved else body.strip()
    subject = _ct(t, "solved_subject" if solved else "reply_subject", org)
    question = " ".join(t.question.split())[:500]
    text = (
        f"{text_body}\n\n{who}\n{org.name}\n\n{_ct(t, 'reply_footer', org)}\n\n"
        f"> {_ct(t, 'your_question', org)}: {question}\n"
    )
    paras = [escape(p).replace("\n", "<br>") for p in text_body.split("\n\n") if p.strip()]
    html = email.button_message(
        heading=org.name,
        lines=paras
        + [
            f"{escape(who)}<br>{escape(org.name)}",
            f'<span style="color:#6b7280">{escape(_ct(t, "your_question", org))}: {escape(question)}</span>',
        ],
        button="",
        link="",
        footer=_ct(t, "reply_footer", org),
    )
    email.send(t.contact.strip(), subject, text, html, reply_to=agent.email, from_name=org.name)


# ---------------- Alerts to the owner: a customer is waiting too long ----------------
def dispatch_owner_alert(org_id: int, user_ids: list[int], title: str, body: str) -> None:
    """Queue an email to the owner and admins. Never raises."""
    if not email.enabled() or not user_ids:
        return
    try:
        _pool.submit(send_owner_alert, org_id, user_ids, title, body)
    except RuntimeError:
        pass


def send_owner_alert(org_id: int, user_ids: list[int], title: str, body: str) -> int:
    sent = 0
    try:
        with session.SessionLocal() as db:
            org = db.get(Organization, org_id)
            people = db.scalars(select(User).where(User.id.in_(user_ids), User.org_id == org_id)).all()
            if not org:
                return 0
            link = config.app_url("inbox")
            subject = f"[{org.name}] {title}"
            text = f"{title}.\n\n{body}\n\nOpen the Inbox to see who is handling it:\n{link}\n"
            html = email.button_message(
                heading=f"{org.name}: a customer is waiting",
                lines=[escape(title) + ".", f"<i>{escape(body)}</i>"],
                button="Open the Inbox",
                link=link,
                footer=f"You get these emails because you're an owner or admin and alerts are on in My account on "
                f"{config.BRAND_NAME}.",
            )
            for person in people:
                try:
                    email.send(person.email, subject, text, html)
                    sent += 1
                except email.EmailError as e:
                    log.warning("late alert to user %s failed: %s", person.id, e)
    except Exception:  # noqa: BLE001 - background job: log, never crash
        log.exception("late alert for org %s failed", org_id)
    return sent


# ---------------- The chat transcript, emailed to the customer after a person helped them ----------------
TRANSCRIPT_TEXT = {
    "en": {
        "subject": "Your chat with {org}",
        "heading": "Your chat with {org}",
        "you": "You",
        "footer": "You're getting this because you left this email address in the chat on {org}'s website.",
    },
    "es": {
        "subject": "Su chat con {org}",
        "heading": "Su chat con {org}",
        "you": "Usted",
        "footer": "Recibe este correo porque dejó esta dirección en el chat del sitio web de {org}.",
    },
}


def dispatch_transcript(chat_id: int) -> None:
    if not email.enabled():
        return
    try:
        _pool.submit(send_transcript, chat_id)
    except RuntimeError:
        pass


def send_transcript(chat_id: int) -> int:
    from app.db.models import Chat, ChatMessage

    try:
        with session.SessionLocal() as db:
            chat = db.get(Chat, chat_id)
            org = db.get(Organization, chat.org_id) if chat else None
            if not chat or not org:
                return 0
            address = chat.visitor_contact if is_email(chat.visitor_contact) else ""
            if not address:
                t = db.scalars(
                    select(Ticket).where(Ticket.chat_id == chat.id, Ticket.contact != "").order_by(Ticket.id.desc())
                ).first()
                address = t.contact if t and is_email(t.contact) else ""
            if not address:
                return 0
            words = TRANSCRIPT_TEXT.get(chat.lang or "en", TRANSCRIPT_TEXT["en"])
            rows = db.scalars(
                select(ChatMessage)
                .where(ChatMessage.chat_id == chat.id, ChatMessage.sender.in_(("visitor", "ai", "agent")))
                .order_by(ChatMessage.id)
            ).all()
            names = {
                u.id: (u.name or u.email.split("@")[0]) for u in db.scalars(select(User).where(User.org_id == org.id))
            }

            def who(m) -> str:
                if m.sender == "visitor":
                    return words["you"]
                return names.get(m.author_id, org.name) if m.sender == "agent" else f"{org.name} (AI)"

            text = "\n\n".join(f"{who(m)}: {m.text}" for m in rows)
            lines = [f"<b>{escape(who(m))}</b><br>{escape(m.text).replace(chr(10), '<br>')}" for m in rows]
            footer = words["footer"].format(org=org.name)
            html = email.button_message(
                heading=words["heading"].format(org=org.name), lines=lines, button="", link="", footer=footer
            )
            email.send(
                address, words["subject"].format(org=org.name), f"{text}\n\n{footer}\n", html, from_name=org.name
            )
            return 1
    except email.EmailError as e:
        log.warning("chat transcript %s failed: %s", chat_id, e)
    except Exception:  # noqa: BLE001 - background job: log, never crash
        log.exception("chat transcript %s failed", chat_id)
    return 0


# ---------------- The morning summary for the owner ----------------
def _fmt_secs(s) -> str:
    if s is None:
        return "no replies yet"
    return f"{s} seconds" if s < 60 else f"{s // 60} min {s % 60:02d} s"


def summary_message(org: Organization, r: dict) -> tuple[str, str, str]:
    """Subject, text and HTML for yesterday's summary."""
    from datetime import date

    day = date.fromisoformat(r["from"]).strftime("%A, %B %-d")
    subject = f"[{org.name}] Yesterday: {r['questions']} questions, {r['answered_by_ai']} answered by AskOwl"
    rows = [
        (
            "Questions",
            f"{r['questions']} ({r['answered_by_ai']} answered by AskOwl, {r['passed_to_team']} passed to your team)",
        ),
        ("Website chats", str(r["chats"])),
        ("Phone calls", f"{r['calls']} ({r['call_minutes']} min)"),
        ("Bookings", f"{r['bookings']} new" + (f", {r['cancelled']} cancelled" if r["cancelled"] else "")),
        ("Team's first reply", _fmt_secs(r["first_reply_seconds"])),
        ("Late replies", str(r["late"])),
        ("Customer ratings", f"{r['happy_percent']}% happy ({r['ratings']})" if r["ratings"] else "none yet"),
    ]
    top = r["top_team_questions"][:3]
    text = f"{org.name} on {day}\n\n" + "\n".join(f"{k}: {v}" for k, v in rows)
    if top:
        text += "\n\nAsked your team most (add these to your documents so AskOwl can answer):\n" + "\n".join(
            f"- {a['question']} ({a['count']})" for a in top
        )
    link = config.app_url("reports")
    text += f"\n\nSee the full report: {link}\n"
    lines = [f"<b>{escape(k)}</b>: {escape(v)}" for k, v in rows]
    if top:
        lines.append(
            "<b>Asked your team most</b> (add these to your documents so AskOwl can answer):<br>"
            + "<br>".join(f"• {escape(a['question'])} ({a['count']})" for a in top)
        )
    html = email.button_message(
        heading=f"{org.name}: yesterday, {day}",
        lines=lines,
        button="Open reports",
        link=link,
        footer="You get this summary each morning as an owner or admin. Turn it off in Reports.",
    )
    return subject, text, html


def send_daily_summaries(db) -> int:
    """Each business, once a day after 8 am its time: email yesterday's numbers to owners and admins
    (only if something happened). Two workers may run this; the day is claimed in the database first."""
    from datetime import datetime, timedelta

    from sqlalchemy import update

    from app.services import reports

    sent = 0
    if not email.enabled():
        return 0
    for org in db.scalars(select(Organization).where(Organization.daily_summary.is_(True))).all():
        now = datetime.now(reports.zone(org))
        today = now.date().isoformat()
        if now.hour < 8 or org.summary_sent_on == today:
            continue
        got = db.execute(
            update(Organization)
            .where(Organization.id == org.id, Organization.summary_sent_on != today)
            .values(summary_sent_on=today)
        )
        db.commit()
        if got.rowcount != 1:
            continue
        r = reports.build(db, org, days=1, end_local_date=now.date() - timedelta(days=1))
        if not (r["questions"] or r["calls"] or r["bookings"] or r["chats"]):
            continue
        people = db.scalars(
            select(User).where(User.org_id == org.id, User.role.in_(("owner", "admin")), User.notify_handoffs.is_(True))
        ).all()
        subject, text, html = summary_message(org, r)
        for p in people:
            try:
                email.send(p.email, subject, text, html)
                sent += 1
            except email.EmailError as e:
                log.warning("daily summary to user %s failed: %s", p.id, e)
    return sent


# ---------------- Booking reminders, changes by the customer, and call summaries ----------------
def send_reminders(db) -> int:
    """The day before: email customers who booked more than 12 hours ahead (a same-day booking just got its
    confirmation). Claimed one by one in the database, so two server workers never send the same reminder."""
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    from app.db.models import Appointment
    from app.services import booking, i18n

    if not email.enabled():
        return 0
    now = datetime.now(UTC)
    rows = db.scalars(
        select(Appointment).where(
            Appointment.status == "booked",
            Appointment.reminder_sent_at.is_(None),
            Appointment.start_at > now + timedelta(hours=1),
            Appointment.start_at <= now + timedelta(hours=24),
        )
    ).all()
    sent = 0
    for a in rows:
        start, created = _utc(a.start_at), _utc(a.created_at)
        org = db.get(Organization, a.org_id)
        if not org or not org.booking_reminders or start - created < timedelta(hours=12):
            continue
        if not booking.is_email(a.customer_contact):
            continue
        got = db.execute(
            update(Appointment)
            .where(Appointment.id == a.id, Appointment.reminder_sent_at.is_(None))
            .values(reminder_sent_at=now)
        )
        db.commit()
        if got.rowcount != 1:
            continue
        lang = a.lang or "en"
        link = booking.manage_url(a)
        v = {
            "service": i18n.business_text(a.service_name, lang),
            "business": org.name,
            "name": a.customer_name,
            "when": booking.when_text(a, org, lang),
            "tz": org.timezone or "America/New_York",
            "link": link,
        }
        ev = {k: escape(str(x)) for k, x in v.items()}
        html = email.button_message(
            heading=i18n.t(lang, "reminder_heading", **v),
            lines=[
                i18n.t(lang, "reminder_hi", **ev),
                f"<b>{ev['service']}</b><br>{ev['when']} ({ev['tz']})",
                i18n.t(lang, "email_change", **ev),
            ],
            button=i18n.t(lang, "email_button", **v),
            link=link,
            footer=i18n.t(lang, "email_footer", **v),
        )
        try:
            email.send(
                a.customer_contact,
                i18n.t(lang, "reminder_subject", **v),
                i18n.t(lang, "reminder_text", **v),
                html,
                from_name=org.name,
            )
            sent += 1
        except email.EmailError as e:
            log.warning("booking reminder %s failed: %s", a.id, e)
    return sent


def _utc(d):
    from datetime import UTC

    return d if d.tzinfo else d.replace(tzinfo=UTC)


def dispatch_booking_change(appointment_id: int, change: str) -> None:
    """The customer moved or cancelled their booking: tell the team (push now, email in the background)."""
    try:
        with session.SessionLocal() as db:
            from app.db.models import Appointment
            from app.services import booking, push

            a = db.get(Appointment, appointment_id)
            org = db.get(Organization, a.org_id) if a else None
            if not a or not org:
                return
            what = "moved their booking" if change == "moved" else "cancelled their booking"
            body = (
                f"{a.service_name}, {booking.when_text(a, org)}"
                if change == "moved"
                else f"{a.service_name} on {booking.when_text(a, org)}"
            )
            push.notify(db, org.id, None, f"{a.customer_name} {what}", body, "appointments", f"booking-{a.id}")
    except Exception:  # noqa: BLE001 - a notification must never break the customer's change
        log.exception("booking change alert %s failed", appointment_id)
    if email.enabled():
        try:
            _pool.submit(send_booking_change, appointment_id, change)
        except RuntimeError:
            pass


def send_booking_change(appointment_id: int, change: str) -> int:
    from app.db.models import Appointment
    from app.services import booking

    sent = 0
    try:
        with session.SessionLocal() as db:
            a = db.get(Appointment, appointment_id)
            org = db.get(Organization, a.org_id) if a else None
            if not a or not org or not booking_alerts_per_org.allow(str(org.id)):
                return 0
            when = booking.when_text(a, org)
            what = f"moved their booking to {when}" if change == "moved" else f"cancelled their booking on {when}"
            subject = f"[{org.name}] {a.customer_name} {what}"
            link = config.app_url("appointments")
            text = f"{a.customer_name} ({a.customer_contact}) {what}.\n\n{a.service_name}\n\nAppointments: {link}\n"
            html = email.button_message(
                heading=f"{org.name}: a customer {'moved' if change == 'moved' else 'cancelled'} a booking",
                lines=[
                    f"<b>{escape(a.customer_name)}</b> ({escape(a.customer_contact)}) {escape(what)}.",
                    escape(a.service_name),
                ],
                button="Open appointments",
                link=link,
                footer=f"You get these emails because alerts are on in My account on {config.BRAND_NAME}.",
            )
            for p in db.scalars(select(User).where(User.org_id == org.id, User.notify_handoffs.is_(True))):
                try:
                    email.send(p.email, subject, text, html)
                    sent += 1
                except email.EmailError as e:
                    log.warning("booking change email to %s failed: %s", p.id, e)
    except Exception:  # noqa: BLE001 - background job: log, never crash
        log.exception("booking change email %s failed", appointment_id)
    return sent


def dispatch_call_summary(call_id: int) -> None:
    if not email.enabled():
        return
    try:
        _pool.submit(send_call_summary, call_id)
    except RuntimeError:
        pass


def send_call_summary(call_id: int) -> int:
    """After each real call: the summary, outcome and caller, to owners and admins who want it."""
    from app.db.models import VoiceCall

    sent = 0
    try:
        with session.SessionLocal() as db:
            c = db.get(VoiceCall, call_id)
            org = db.get(Organization, c.org_id) if c else None
            if not c or not org or c.provider == "test" or c.status in ("spam", "screening") or not c.turns:
                return 0
            people = db.scalars(
                select(User).where(
                    User.org_id == org.id, User.role.in_(("owner", "admin")), User.notify_calls.is_(True)
                )
            ).all()
            if not people or not booking_alerts_per_org.allow(f"call-{org.id}"):
                return 0
            mins = f"{c.duration_seconds // 60} min {c.duration_seconds % 60:02d} s"
            who = c.caller or "A caller"
            outcome = (c.outcome or "").replace("_", " ")
            subject = f"[{org.name}] Call from {who} ({mins}){': ' + outcome if outcome else ''}"
            link = config.app_url("calls")
            text = f"Call from {who}, {mins}.\n\n{c.summary}\n\nTranscript: {link}\n"
            html = email.button_message(
                heading=f"{org.name}: call from {who}",
                lines=[
                    f"<b>{escape(mins)}</b>{(' · ' + escape(outcome)) if outcome else ''}",
                    escape(c.summary).replace("\n", "<br>"),
                ],
                button="Open the transcript",
                link=link,
                footer="You get this after every call as an owner or admin. Turn it off in My account.",
            )
            for p in people:
                try:
                    email.send(p.email, subject, text, html)
                    sent += 1
                except email.EmailError as e:
                    log.warning("call summary to %s failed: %s", p.id, e)
    except Exception:  # noqa: BLE001 - background job: log, never crash
        log.exception("call summary %s failed", call_id)
    return sent


# ---------------- Free trial emails (turn trials into paying customers) ----------------
def trial_message(org: Organization, kind: str, r: dict | None = None) -> tuple[str, str, str]:
    """kind: s = day 3, the chat isn't on their website yet; w = 3 days left, with what AskOwl did;
    e = the trial ended."""
    name = org.name
    if kind == "s":
        subject = f"Put {name}'s assistant on your website (2 minutes)"
        lines = [
            "Your AskOwl assistant is ready, but it isn't on your website yet, so customers can't use it.",
            "Open Website & phone in your dashboard, copy the one line shown there, and paste it into your site "
            "(guides for WordPress, Wix, Squarespace, Shopify and Webflow are right there).",
            "Prefer not to touch the website? Use the button there to email the steps to your web developer.",
        ]
        button, link = "Add it to my website", config.app_url("install")
    elif kind == "w":
        r = r or {}
        bits = [
            f"{r.get('answered_by_ai', 0)} questions answered by the assistant",
            f"{r.get('passed_to_team', 0)} customers passed to your team",
            f"{r.get('bookings', 0)} bookings",
        ]
        if r.get("calls"):
            bits.append(f"{r['calls']} phone calls")
        subject = f"3 days left on your AskOwl trial: here's what it did for {name}"
        lines = [
            "Your free trial ends in 3 days. So far your assistant handled:",
            " · ".join(bits) + ".",
            "Choose a plan now and nothing changes for your customers: the assistant keeps answering, and you "
            "won't be charged until the trial ends.",
        ]
        button, link = "Choose a plan", config.app_url("billing")
    else:
        subject = f"Your AskOwl trial for {name} has ended"
        lines = [
            "Your free trial has ended, so your assistant has stopped answering customers for now.",
            "Everything you set up is still there: your information, conversations, team and settings. Choose a "
            "plan and it starts answering again straight away.",
        ]
        button, link = "Choose a plan", config.app_url("billing")
    text = "\n\n".join(lines) + f"\n\n{button}: {link}\n"
    html = email.button_message(
        heading=subject,
        lines=[escape(x) for x in lines],
        button=button,
        link=link,
        footer=f"You get this because you started a free trial of {config.BRAND_NAME}.",
    )
    return subject, text, html


def send_trial_emails(db) -> int:
    """The three trial emails, each once per business (claimed in the database, safe with two workers)."""
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import update

    from app.services import plans, reports

    if not email.enabled() or not plans.billing_on():
        return 0
    now, sent = datetime.now(UTC), 0
    for org in db.scalars(select(Organization).where(Organization.plan == "trial")).all():
        end = (
            org.trial_ends_at.replace(tzinfo=UTC)
            if org.trial_ends_at and not org.trial_ends_at.tzinfo
            else org.trial_ends_at
        )
        start = org.created_at.replace(tzinfo=UTC) if org.created_at and not org.created_at.tzinfo else org.created_at
        if not end or not start:
            continue
        done = org.trial_emails or ""
        kind = ""
        if "e" not in done and end <= now < end + timedelta(days=3):
            kind = "e"
        elif "w" not in done and now < end <= now + timedelta(days=3) and now - start >= timedelta(days=5):
            kind = "w"
        elif "s" not in done and org.widget_seen_at is None and now - start >= timedelta(days=3) and now < end:
            kind = "s"
        if not kind:
            continue
        got = db.execute(
            update(Organization)
            .where(Organization.id == org.id, Organization.trial_emails == done)
            .values(trial_emails=done + kind)
        )
        db.commit()
        if got.rowcount != 1:
            continue
        r = reports.build(db, org, days=14) if kind == "w" else None
        subject, text, html = trial_message(org, kind, r)
        owners = db.scalars(select(User).where(User.org_id == org.id, User.role.in_(("owner", "admin")))).all()
        for p in owners:
            try:
                email.send(p.email, subject, text, html, from_name="AskOwl")
                sent += 1
            except email.EmailError as e:
                log.warning("trial email to user %s failed: %s", p.id, e)
    return sent
