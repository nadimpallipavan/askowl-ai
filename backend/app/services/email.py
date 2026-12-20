"""Outgoing email over SMTP (no extra packages). Used for team invites.

Works with any SMTP service. Examples for backend/.env or deploy/.env:
    Gmail:  SMTP_HOST=smtp.gmail.com      SMTP_PORT=587  SMTP_USER=you@gmail.com  SMTP_PASSWORD=<16-char app password>
    Brevo:  SMTP_HOST=smtp-relay.brevo.com SMTP_PORT=587  SMTP_USER=<Brevo SMTP login> SMTP_PASSWORD=<SMTP key>
            SMTP_FROM=<a sender address verified in Brevo>
"""

import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from html import escape

from app.core import config


class EmailError(Exception):
    """Sending failed; the message is safe to show (never contains the password)."""


def enabled() -> bool:
    return bool(config.SMTP_HOST and config.SMTP_FROM)


def _one_line(text: str) -> str:
    return " ".join(str(text).split())  # no line breaks in headers


def send(to: str, subject: str, text: str, html: str | None = None, reply_to: str = "", from_name: str = "") -> None:
    """Send one email. from_name shows a business's own name; replies go to reply_to when given."""
    if not enabled():
        raise EmailError("Email is not set up on this server.")
    msg = EmailMessage()
    msg["From"] = formataddr((_one_line(from_name or config.SMTP_FROM_NAME)[:80], config.SMTP_FROM))
    msg["To"] = _one_line(to)
    if reply_to:
        msg["Reply-To"] = _one_line(reply_to)
    msg["Subject"] = _one_line(subject)
    msg["Message-ID"] = make_msgid(domain=config.SMTP_FROM.rsplit("@", 1)[-1] or None)
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")

    context = ssl.create_default_context()
    try:
        if config.SMTP_SECURITY == "ssl":
            server = smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT, timeout=15, context=context)
        else:
            server = smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=15)
        with server:
            if config.SMTP_SECURITY == "starttls":
                server.starttls(context=context)  # "none" is only for a local test mail server
            if config.SMTP_USER:
                server.login(config.SMTP_USER, config.SMTP_PASSWORD)
            server.send_message(msg)
    except smtplib.SMTPAuthenticationError as e:
        raise EmailError("The email service rejected the login. Check SMTP_USER and SMTP_PASSWORD.") from e
    except smtplib.SMTPRecipientsRefused as e:
        raise EmailError("The email service refused this address.") from e
    except smtplib.SMTPSenderRefused as e:
        raise EmailError("The email service refused the sender. Check SMTP_FROM is allowed to send.") from e
    except (smtplib.SMTPException, OSError) as e:
        raise EmailError(f"Couldn't reach the email service ({type(e).__name__}).") from e


ROLE_TEXT = {
    "agent": "answer customer questions and handle tickets",
    "admin": "manage the assistant, documents, settings and team",
    "owner": "manage everything, including the team and owners",
}


def button_message(heading: str, lines: list[str], button: str, link: str, footer: str) -> str:
    """A simple branded HTML email with one button (or none, when button is empty). Every value is escaped."""
    font = "font-family:-apple-system,Segoe UI,Arial,sans-serif"
    table = 'role="presentation" width="100%" cellpadding="0" cellspacing="0"'
    card = "max-width:520px;background:#fff;border:1px solid #e5e7eb;border-radius:12px"
    btn = (
        "display:inline-block;background:#2c3285;color:#fff;text-decoration:none;"
        "padding:12px 20px;border-radius:8px;font-weight:600"
    )
    small = "font-size:13px;color:#6b7280"
    paragraphs = "".join(f'<p style="margin:0 0 12px">{line}</p>' for line in lines)  # lines are pre-escaped HTML
    return (
        f'<!DOCTYPE html><html><body style="margin:0;background:#f5f6f8;{font};color:#111827">'
        f'<table {table}><tr><td align="center" style="padding:32px 12px">'
        f'<table {table} style="{card}">'
        f'<tr><td style="padding:28px 28px 8px;font-size:18px;font-weight:700">{escape(heading)}</td></tr>'
        f'<tr><td style="padding:8px 28px;font-size:15px;line-height:1.55">{paragraphs}'
        + (
            f'<a href="{escape(link, quote=True)}" style="{btn};margin-top:8px">{escape(button)}</a>'
            f'<p style="margin:20px 0 0;{small}">{escape(footer)} '
            f"If the button doesn't work, copy this address into your browser:<br>"
            f'<span style="word-break:break-all">{escape(link)}</span></p>'
            if button
            else f'<p style="margin:20px 0 0;{small}">{escape(footer)}</p>'
        )
        + '<div style="height:24px"></div>'
        + "</td></tr></table></td></tr></table></body></html>"
    )


def invite_message(business: str, inviter: str, role: str, link: str, days: int) -> tuple[str, str, str]:
    """Subject, plain text and HTML for a team invite."""
    role_name = role.capitalize()
    does = ROLE_TEXT.get(role, "")
    subject = f"{inviter} invited you to join {business} on {config.BRAND_NAME}"
    text = (
        f"Hi,\n\n{inviter} invited you to join {business} on {config.BRAND_NAME} as {role_name}, "
        f"so you can {does}.\n\nOpen this link, choose a password, and you're in:\n{link}\n\n"
        f"The link works once and stops working after {days} days. "
        "If you weren't expecting this, you can ignore this email.\n"
    )
    html = button_message(
        heading=config.BRAND_NAME,
        lines=[
            f"<b>{escape(inviter)}</b> invited you to join <b>{escape(business)}</b> as <b>{escape(role_name)}</b>, "
            f"so you can {escape(does)}.",
            "Choose a password and you're in.",
        ],
        button=f"Join {business}",
        link=link,
        footer=f"The link works once and stops working after {days} days. "
        "If you weren't expecting this, you can ignore this email.",
    )
    return subject, text, html
