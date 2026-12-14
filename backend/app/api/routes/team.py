"""Team members: invite links, roles, removal. Accepting an invite needs no login."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import Current, admin
from app.api.routes.auth import session_for
from app.db.models import Organization
from app.db.session import get_db
from app.schemas import AcceptInviteIn, InviteIn, RoleIn
from app.services import team

router = APIRouter(tags=["team"])


def _fail(e: Exception):
    if isinstance(e, LookupError):
        raise HTTPException(404, "Not found.") from e
    raise HTTPException(400, str(e)) from e


@router.get("/api/team")
def list_team(cur: Current = Depends(admin), db: Session = Depends(get_db)):
    return team.members(db, cur.org) | {"me": cur.user.id, "my_role": cur.user.role}


@router.post("/api/team/invites", status_code=201)
def invite(body: InviteIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    try:
        inv, token = team.create_invite(db, cur.user, body.email, body.role)
    except team.TeamError as e:
        _fail(e)
    # The link is shown once; only a fingerprint of it is stored.
    return {
        "id": inv.id,
        "email": inv.email,
        "role": inv.role,
        "expires_at": inv.expires_at.isoformat(),
        "link": team.invite_link(token),
    }


@router.delete("/api/team/invites/{invite_id}", status_code=204)
def cancel(invite_id: int, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    try:
        team.cancel_invite(db, cur.user, invite_id)
    except (team.TeamError, LookupError) as e:
        _fail(e)


@router.patch("/api/team/members/{member_id}")
def set_role(member_id: int, body: RoleIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    try:
        m = team.change_role(db, cur.user, member_id, body.role)
    except (team.TeamError, LookupError) as e:
        _fail(e)
    return {"id": m.id, "role": m.role}


@router.delete("/api/team/members/{member_id}", status_code=204)
def remove(member_id: int, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    try:
        team.remove(db, cur.user, member_id)
    except (team.TeamError, LookupError) as e:
        _fail(e)


@router.get("/api/invites/{token}")
def invite_info(token: str, db: Session = Depends(get_db)):
    inv = team.find_invite(db, token)
    if not inv:
        raise HTTPException(404, "This invite link is not valid any more. Ask for a new one.")
    org = db.get(Organization, inv.org_id)
    return {"business": org.name if org else "", "email": inv.email, "role": inv.role}


@router.post("/api/invites/{token}/accept", status_code=201)
def accept(token: str, body: AcceptInviteIn, db: Session = Depends(get_db)):
    try:
        user = team.accept_invite(db, token, body.password, body.name)
    except team.TeamError as e:
        _fail(e)
    return session_for(user)
