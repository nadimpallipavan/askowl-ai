"""Password changes and "forgot password" links.

A reset link carries a random token; only its SHA-256 is stored. It works once and expires after
RESET_MINUTES. Any password change bumps users.token_version, which logs out every older login.
"""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from html import escape

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core import config
from app.core.security import hash_password
from app.db.models import PasswordReset, User
from app.services import email


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


def set_password(db: Session, user: User, new_password: str) -> None:
    user.password_hash = hash_password(new_password)
    user.token_version = (user.token_version or 0) + 1  # logs out every other device
    db.execute(delete(PasswordReset).where(PasswordReset.user_id == user.id))
    db.commit()


def reset_link(token: str) -> str:
    return f"{config.PUBLIC_BASE_URL.rstrip('/')}/#reset={token}"


def create_reset(db: Session, user: User) -> str:
    db.execute(delete(PasswordReset).where(PasswordReset.user_id == user.id))  # only the newest link works
    token = secrets.token_urlsafe(32)
    db.add(
        PasswordReset(
            user_id=user.id, token_hash=_hash(token), expires_at=_now() + timedelta(minutes=config.RESET_MINUTES)
        )
    )
    db.commit()
    return token


def send_reset_email(db: Session, address: str) -> None:
    """Email a reset link if the address has an account. Says nothing either way (no account guessing)."""
    user = db.scalar(select(User).where(User.email == address.strip().lower()))
    if not user or not email.enabled():
        return
    link = reset_link(create_reset(db, user))
    minutes = config.RESET_MINUTES
    subject = f"Reset your {config.BRAND_NAME} password"
    text = (
        f"Hi,\n\nSomeone (hopefully you) asked to reset the password for {user.email} on {config.BRAND_NAME}.\n\n"
        f"Choose a new password here:\n{link}\n\nThe link works once and stops working after {minutes} minutes.\n"
        "If you didn't ask for this, ignore this email; your password stays the same.\n"
    )
    try:
        email.send(
            user.email,
            subject,
            text,
            email.button_message(
                heading=f"Reset your {config.BRAND_NAME} password",
                lines=[f"Someone (hopefully you) asked to reset the password for <b>{escape(user.email)}</b>."],
                button="Choose a new password",
                link=link,
                footer=f"The link works once and stops working after {minutes} minutes. "
                "If you didn't ask for this, ignore this email; your password stays the same.",
            ),
        )
    except email.EmailError:
        pass  # the visitor still sees the same message; the owner can check with "Send me a test email"


def find_reset(db: Session, token: str) -> PasswordReset | None:
    if not token or len(token) > 200:
        return None
    reset = db.scalar(select(PasswordReset).where(PasswordReset.token_hash == _hash(token)))
    if not reset or reset.expires_at <= _now():
        return None
    return reset


def use_reset(db: Session, token: str, new_password: str) -> User | None:
    reset = find_reset(db, token)
    if not reset:
        return None
    user = db.get(User, reset.user_id)
    if not user:
        return None
    set_password(db, user, new_password)  # also deletes this (and any other) reset link
    return user
