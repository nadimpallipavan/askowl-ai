from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Current, current
from app.core.security import create_token, hash_password, verify_password
from app.db.models import User
from app.db.session import get_db
from app.schemas import LoginRequest, PasswordChangeIn, SignupRequest
from app.services import orgs

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _profile(user: User) -> dict:
    return {
        "user": {"id": user.id, "email": user.email, "name": user.name, "role": user.role},
        "org": {"id": user.org.id, "name": user.org.name, "slug": user.org.slug},
    }


def session_for(user: User) -> dict:
    return {"token": create_token(user.id, user.org_id), **_profile(user)}


@router.post("/signup", status_code=201)
def signup(body: SignupRequest, db: Session = Depends(get_db)):
    """Create a new business account and its owner."""
    try:
        user = orgs.create_org_with_owner(db, body.business_name, body.email, body.password, body.name)
    except orgs.EmailTakenError as e:
        raise HTTPException(409, str(e)) from e
    return session_for(user)


@router.post("/login")
def login(body: LoginRequest, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.email == body.email.strip().lower()))
    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Wrong email or password.")
    return session_for(user)


@router.get("/me")
def me(cur: Current = Depends(current)):
    return _profile(cur.user)


@router.post("/password", status_code=204)
def change_password(body: PasswordChangeIn, cur: Current = Depends(current), db: Session = Depends(get_db)):
    if not verify_password(body.current_password, cur.user.password_hash):
        raise HTTPException(400, "Your current password is not right.")
    cur.user.password_hash = hash_password(body.new_password)
    db.commit()
