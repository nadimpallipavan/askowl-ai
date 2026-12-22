"""Rules before an account is made: real email, one business per company domain, a decent password, no bots.

Layers, cheapest first (no extra friction for honest people):
- a hidden form field and a too-fast check catch scripted sign-ups,
- temporary (disposable) email addresses are refused,
- one AskOwl business per company email domain: colleagues ask the owner for an invite instead,
- very common passwords are refused,
- the email address is confirmed before the chat goes live on the business's website (verify.py).
"""

import hashlib
import secrets
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import config
from app.db.models import Organization, User

# Temporary inbox services (the common ones; extend as you spot more in HQ).
DISPOSABLE = frozenset(
    """
    mailinator.com mailinator.net mailinator2.com guerrillamail.com guerrillamail.net guerrillamail.org
    guerrillamail.biz guerrillamail.de grr.la sharklasers.com spam4.me pokemail.net 10minutemail.com
    10minutemail.net 10minutemail.co.uk 10minemail.com 20minutemail.com temp-mail.org temp-mail.io tempmail.com
    tempmail.net tempmail.dev tempmailo.com tempr.email tempail.com tempinbox.com throwawaymail.com
    trashmail.com trashmail.de trashmail.net trash-mail.com yopmail.com yopmail.net yopmail.fr getnada.com
    nada.email dispostable.com maildrop.cc mailnesia.com mintemail.com mohmal.com moakt.com fakeinbox.com
    fakemail.net emailondeck.com mailcatch.com mytemp.email spamgourmet.com burnermail.io inboxkitten.com
    mail.tm mail.gw emailfake.com crazymailing.com discard.email discardmail.com mailpoof.com
    tempmailaddress.com instant-mail.de luxusmail.org spambox.us mvrht.com owlymail.com harakirimail.com
    33mail.com anonaddy.me getairmail.com mailsac.com tmail.ws tmpmail.org tmpmail.net linshiyouxiang.net
    byom.de wegwerfmail.de einrot.com cuvox.de armyspy.com dayrep.com fleckens.hu gustr.com jourrapide.com
    rhyta.com superrito.com teleworm.us 1secmail.com 1secmail.net 1secmail.org esiix.com wwjmp.com xojxe.com
    """.split()
)

# Personal email providers: many unrelated people share these, so the one-business-per-domain rule skips them.
FREE_PROVIDERS = frozenset(
    """
    gmail.com googlemail.com outlook.com hotmail.com hotmail.co.uk live.com msn.com yahoo.com yahoo.co.uk yahoo.co.in
    ymail.com rocketmail.com aol.com icloud.com me.com mac.com proton.me protonmail.com pm.me zoho.com zohomail.com
    gmx.com gmx.net gmx.de web.de mail.com yandex.com yandex.ru mail.ru inbox.com fastmail.com hey.com tutanota.com
    tuta.io comcast.net verizon.net att.net sbcglobal.net bellsouth.net cox.net charter.net earthlink.net qq.com
    163.com 126.com rediffmail.com naver.com daum.net hanmail.net libero.it orange.fr free.fr laposte.net t-online.de
    """.split()
)

COMMON_PASSWORDS = frozenset(
    """
    password password1 password12 password123 password1234 passw0rd p@ssw0rd p@ssword 12345678 123456789 1234567890
    11111111 00000000 87654321 qwerty123 qwertyuiop qwerty12 1q2w3e4r 1qaz2wsx abc12345 abcd1234 iloveyou
    welcome1 welcome123 letmein1 letmein123 admin123 administrator changeme changeme1 sunshine1 princess1
    football1 baseball1 monkey123 dragon123 master123 superman1 trustno1 starwars1 whatever1 freedom1
    askowl123 askowl1234 business1 business123 company1 company123 test1234 testtest secret123
    """.split()
)


class SignupBlockedError(ValueError):
    """A sign-up the rules refuse. code tells the page what to show (e.g. "domain_taken")."""

    def __init__(self, message: str, code: str = "blocked", status: int = 400):
        super().__init__(message)
        self.code, self.status = code, status


def domain(email: str) -> str:
    return email.strip().lower().rsplit("@", 1)[-1]


def check_bot(website: str, elapsed_ms: int) -> None:
    """The sign-up page has a hidden "website" box people never see, and says how long the form was open."""
    if website.strip():
        raise SignupBlockedError("Something went wrong. Please reload the page and try again.", "bot")
    if 0 < elapsed_ms < config.SIGNUP_MIN_MS:
        raise SignupBlockedError("That was quick! Please check your details and try again.", "too_fast")


def check_email(email: str) -> None:
    d = domain(email)
    if d in DISPOSABLE or any(d.endswith("." + x) for x in DISPOSABLE):
        raise SignupBlockedError(
            "Temporary email addresses can't be used. Please sign up with your business or personal email.",
            "disposable",
        )


def check_password(password: str, email: str) -> None:
    p = password.strip().lower()
    local = email.split("@", 1)[0].lower()
    if p in COMMON_PASSWORDS or len(set(p)) < 3 or p == local or p == email.lower():
        raise SignupBlockedError(
            "Please choose a stronger password: at least 8 characters and not a common one like \"password123\".",
            "weak_password",
        )


def company_account(db: Session, email: str) -> Organization | None:
    """The business already using AskOwl with this company email domain (never for Gmail, Outlook and the like)."""
    if not config.SIGNUP_ONE_PER_DOMAIN:
        return None
    d = domain(email)
    if d in FREE_PROVIDERS:
        return None
    user = db.scalar(select(User).where(User.email.like(f"%@{d}")).order_by(User.id).limit(1))
    return user.org if user else None


def check_domain(db: Session, email: str) -> None:
    if company_account(db, email):
        raise SignupBlockedError(
            f"Your company ({domain(email)}) already has an AskOwl account. Ask its owner to invite you, "
            "and you'll join the same account. We can send them a request for you.",
            "domain_taken",
            409,
        )


def check_signup(db: Session, email: str, password: str | None, website: str = "", elapsed_ms: int = 0) -> None:
    """All the rules for a new account, in order. Raises SignupBlockedError."""
    check_bot(website, elapsed_ms)
    check_email(email)
    if password is not None:
        check_password(password, email)
    check_domain(db, email)


# ---------------- email verification ----------------
def new_verify_token(org: Organization) -> str:
    token = secrets.token_urlsafe(32)
    org.verify_token_hash = hashlib.sha256(token.encode()).hexdigest()
    org.verify_sent_at = datetime.now(UTC)
    return token


def find_by_token(db: Session, token: str) -> Organization | None:
    if not token or len(token) > 100:
        return None
    digest = hashlib.sha256(token.encode()).hexdigest()
    return db.scalar(select(Organization).where(Organization.verify_token_hash == digest))
