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
            link = f"{config.PUBLIC_BASE_URL.rstrip('/')}/#tickets"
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
