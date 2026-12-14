"""Team members of a business: invite links, roles and removal.

Roles: owner > admin > agent (see app.core.roles).
- Admins and owners can invite people, change roles and remove members.
- Only owners can make someone an owner, or change or remove an owner.
- A business always keeps at least one owner, and nobody changes their own role or removes themselves.
Invite links carry a random token; only its SHA-256 is stored. Links expire after INVITE_DAYS.
"""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import config
from app.core.roles import can
from app.core.security import hash_password, no_password
from app.db.models import Invite, Organization, User


class TeamError(Exception):
    """A rule was broken; the message is safe to show to the user."""


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _now() -> datetime:
    return datetime.now(UTC)


def invite_link(token: str) -> str:
    # The token goes after "#", so it never reaches server logs or other sites.
    return config.app_url(f"invite={token}")


def _owners(db: Session, org: Organization) -> int:
    return db.scalar(select(func.count(User.id)).where(User.org_id == org.id, User.role == "owner")) or 0


def members(db: Session, org: Organization) -> dict:
    users = db.scalars(select(User).where(User.org_id == org.id).order_by(User.created_at)).all()
    invites = db.scalars(
        select(Invite).where(Invite.org_id == org.id, Invite.expires_at > _now()).order_by(Invite.created_at.desc())
    ).all()
    return {
        "members": [
            {"id": u.id, "email": u.email, "name": u.name, "role": u.role, "joined_at": u.created_at.isoformat()}
            for u in users
        ],
        "invites": [
            {"id": i.id, "email": i.email, "role": i.role, "expires_at": i.expires_at.isoformat()} for i in invites
        ],
    }


def create_invite(db: Session, actor: User, email: str, role: str) -> tuple[Invite, str]:
    email = email.strip().lower()
    if role == "owner" and not can(actor, "owner"):
        raise TeamError("Only an owner can invite another owner.")
    if db.scalar(select(User.id).where(User.email == email)):
        raise TeamError("This email already has an AskOwl account. Each email can belong to one business.")
    # A new invite to the same email replaces the old one, so only the newest link works.
    for old in db.scalars(select(Invite).where(Invite.org_id == actor.org_id, Invite.email == email)):
        db.delete(old)
    token = secrets.token_urlsafe(32)
    invite = Invite(
        org_id=actor.org_id,
        email=email,
        role=role,
        token_hash=_hash(token),
        invited_by_id=actor.id,
        expires_at=_now() + timedelta(days=config.INVITE_DAYS),
    )
    db.add(invite)
    db.commit()
    db.refresh(invite)
    return invite, token


def cancel_invite(db: Session, actor: User, invite_id: int) -> None:
    invite = db.get(Invite, invite_id)
    if not invite or invite.org_id != actor.org_id:
        raise LookupError
    if invite.role == "owner" and not can(actor, "owner"):
        raise TeamError("Only an owner can cancel an owner invite.")
    db.delete(invite)
    db.commit()


def find_invite(db: Session, token: str) -> Invite | None:
    if not token or len(token) > 200:
        return None
    invite = db.scalar(select(Invite).where(Invite.token_hash == _hash(token)))
    if not invite or invite.expires_at <= _now():
        return None
    return invite


def accept_invite(
    db: Session, token: str, password: str | None, name: str = "", email: str = "", google_sub: str = ""
) -> User:
    """Join with a new password, or (email + google_sub given) with the Google account of the invited email."""
    invite = find_invite(db, token)
    if not invite:
        raise TeamError("This invite link is not valid any more. Ask for a new one.")
    if google_sub and email.lower() != invite.email.lower():
        raise TeamError(f"This invite is for {invite.email}. Choose that Google account, or set a password instead.")
    if db.scalar(select(User.id).where(User.email == invite.email)):
        raise TeamError("This email already has an AskOwl account. Log in instead.")
    user = User(
        org_id=invite.org_id,
        email=invite.email,
        name=name.strip()[:200],
        role=invite.role,
        password_hash=hash_password(password) if password else no_password(),
        google_sub=google_sub,
    )
    db.add(user)
    db.delete(invite)  # one use only
    db.commit()
    db.refresh(user)
    return user


def _member(db: Session, actor: User, member_id: int) -> User:
    member = db.get(User, member_id)
    if not member or member.org_id != actor.org_id:
        raise LookupError
    if member.id == actor.id:
        raise TeamError("You can't change your own access. Ask another owner.")
    if member.role == "owner" and not can(actor, "owner"):
        raise TeamError("Only an owner can change or remove an owner.")
    return member


def change_role(db: Session, actor: User, member_id: int, role: str) -> User:
    member = _member(db, actor, member_id)
    if role == "owner" and not can(actor, "owner"):
        raise TeamError("Only an owner can make someone an owner.")
    if member.role == "owner" and role != "owner" and _owners(db, actor.org) <= 1:
        raise TeamError("A business needs at least one owner.")
    member.role = role
    db.commit()
    return member


def remove(db: Session, actor: User, member_id: int) -> None:
    member = _member(db, actor, member_id)
    if member.role == "owner" and _owners(db, actor.org) <= 1:
        raise TeamError("A business needs at least one owner.")
    db.delete(member)  # their login stops working at once (every request re-reads the user)
    db.commit()
