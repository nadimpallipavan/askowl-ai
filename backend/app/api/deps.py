"""Shared dependencies: database session and the logged-in user's business."""

from dataclasses import dataclass

from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app.core.roles import can
from app.core.security import decode_token
from app.db.models import Organization, User
from app.db.session import get_db


@dataclass
class Current:
    user: User
    org: Organization


def current(authorization: str = Header(""), db: Session = Depends(get_db)) -> Current:
    token = authorization.removeprefix("Bearer ").strip()
    payload = decode_token(token) if token else None
    if not payload:
        raise HTTPException(401, "Please log in.")
    user = db.get(User, int(payload["sub"]))
    if not user or user.org_id != payload.get("org") or payload.get("ver", 0) != (user.token_version or 0):
        raise HTTPException(401, "Session expired. Please log in again.")
    return Current(user=user, org=user.org)


def admin(cur: Current = Depends(current)) -> Current:
    """Changes to documents, settings, tests, invoices, research and the team: admins and owners."""
    if not can(cur.user, "admin"):
        raise HTTPException(403, "Only an admin or owner can do this. Ask your account owner.")
    return cur
