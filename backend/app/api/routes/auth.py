from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Current, current
from app.core import config
from app.core.ratelimit import Limiter, client_ip, wait_text
from app.core.security import create_token, verify_password
from app.db.models import User
from app.db.session import get_db
from app.schemas import ForgotIn, GoogleSignIn, LoginRequest, PasswordChangeIn, ProfileIn, ResetIn, SignupRequest
from app.services import email, google_auth, hq, orgs, passwords

router = APIRouter(prefix="/api/auth", tags=["auth"])

# Slow down password guessing: wrong passwords per email, and per visitor address, in 15 minutes.
login_fails_email = Limiter(10, 15 * 60)
login_fails_ip = Limiter(30, 15 * 60)
# "Forgot password" requests: per email and per visitor address, per hour.
forgot_email = Limiter(3, 60 * 60)
forgot_ip = Limiter(10, 60 * 60)
reset_tries_ip = Limiter(20, 60 * 60)
google_ip = Limiter(30, 15 * 60)

_FORGOT_REPLY = "If that email has an account, we've sent a link to reset the password. Check your inbox and spam."


def _too_many(seconds: float, what: str):
    raise HTTPException(429, f"Too many {what}. Please wait {wait_text(seconds)} and try again.")


def _profile(user: User) -> dict:
    return {
        "user": {
            "id": user.id,
            "email": user.email,
            "name": user.name,
            "role": user.role,
            "notify_handoffs": bool(user.notify_handoffs),
            "notify_calls": bool(user.notify_calls),
            "has_password": user.has_password,
            "google": bool(user.google_sub),
            "platform_admin": hq.is_admin(user),
        },
        "org": {"id": user.org.id, "name": user.org.name, "slug": user.org.slug},
    }


def session_for(user: User) -> dict:
    return {"token": create_token(user.id, user.org_id, user.token_version or 0), **_profile(user)}


_signups: dict[str, list[float]] = {}


def _signup_allowed(ip: str) -> bool:
    """At most SIGNUPS_PER_IP_DAY new accounts a day from one address (stops trial farming)."""
    import time

    if not config.SIGNUPS_PER_IP_DAY:
        return True
    now = time.time()
    recent = [t for t in _signups.get(ip, []) if now - t < 86400]
    if len(recent) >= config.SIGNUPS_PER_IP_DAY:
        _signups[ip] = recent
        return False
    _signups[ip] = recent + [now]
    if len(_signups) > 5000:
        _signups.clear()
    return True


@router.post("/signup", status_code=201)
def signup(body: SignupRequest, request: Request, db: Session = Depends(get_db)):
    """Create a new business account and its owner."""
    if not _signup_allowed(client_ip(request)):
        raise HTTPException(429, "Too many new accounts from this connection today. Please try again tomorrow.")
    try:
        user = orgs.create_org_with_owner(
            db, body.business_name, body.email, body.password, body.name, source=body.source
        )
    except orgs.EmailTakenError as e:
        raise HTTPException(409, str(e)) from e
    return session_for(user)


@router.post("/login")
def login(body: LoginRequest, request: Request, db: Session = Depends(get_db)):
    address, ip = body.email.strip().lower()[:254], client_ip(request)
    wait = max(login_fails_email.blocked(address), login_fails_ip.blocked(ip))
    if wait:
        _too_many(wait, "wrong passwords")
    user = db.scalar(select(User).where(User.email == address))
    if not user or not verify_password(body.password, user.password_hash):
        login_fails_email.hit(address)
        login_fails_ip.hit(ip)
        raise HTTPException(401, "Wrong email or password.")
    login_fails_email.reset(address)
    return session_for(user)


def google_user(db: Session, claims: dict) -> User | None:
    """The account for this Google login: matched by Google id, else by the verified email (then linked)."""
    user = db.scalar(select(User).where(User.google_sub == claims["sub"]))
    if user:
        return user
    user = db.scalar(select(User).where(User.email == claims["email"]))
    if user and user.google_sub and user.google_sub != claims["sub"]:
        raise HTTPException(401, "This email is linked to a different Google account.")
    if user:
        user.google_sub = claims["sub"]
        db.commit()
    return user


@router.post("/google")
def google(body: GoogleSignIn, request: Request, db: Session = Depends(get_db)):
    """Log in, or create an account, with a Google ID token from the "Sign in with Google" button."""
    ip = client_ip(request)
    wait = google_ip.blocked(ip)
    if wait:
        _too_many(wait, "sign-in attempts")
    try:
        claims = google_auth.verify(body.credential)
    except google_auth.GoogleAuthError as e:
        google_ip.hit(ip)
        raise HTTPException(401, str(e)) from e
    user = google_user(db, claims)
    if user:
        return session_for(user)
    if len(body.business_name.strip()) < 2:
        # New person: the page asks for the business name, then sends the same token again.
        return {"need_business": True, "email": claims["email"], "name": claims.get("name", "")}
    if not _signup_allowed(ip):
        raise HTTPException(429, "Too many new accounts from this connection today. Please try again tomorrow.")
    try:
        user = orgs.create_org_with_owner(
            db,
            body.business_name,
            claims["email"],
            None,
            claims.get("name", ""),
            google_sub=claims["sub"],
            source=body.source,
        )
    except orgs.EmailTakenError as e:
        raise HTTPException(409, str(e)) from e
    return session_for(user)


@router.post("/forgot")
def forgot(body: ForgotIn, request: Request, db: Session = Depends(get_db)):
    """Email a reset link. The reply is the same whether or not the email has an account."""
    if not forgot_ip.allow(client_ip(request)):
        _too_many(forgot_ip.blocked(client_ip(request)), "requests")
    if not email.enabled():
        raise HTTPException(503, "Password reset by email isn't turned on for this server. Ask your account owner.")
    address = body.email.strip().lower()[:254]
    if forgot_email.allow(address):
        passwords.send_reset_email(db, address)
    return {"message": _FORGOT_REPLY, "minutes": config.RESET_MINUTES}


@router.get("/reset/{token}")
def reset_info(token: str, db: Session = Depends(get_db)):
    reset = passwords.find_reset(db, token)
    user = db.get(User, reset.user_id) if reset else None
    if not user:
        raise HTTPException(404, "This reset link is not valid any more. Ask for a new one.")
    return {"email": user.email}


@router.post("/reset/{token}")
def reset(token: str, body: ResetIn, request: Request, db: Session = Depends(get_db)):
    if not reset_tries_ip.allow(client_ip(request)):
        _too_many(reset_tries_ip.blocked(client_ip(request)), "tries")
    user = passwords.use_reset(db, token, body.password)
    if not user:
        raise HTTPException(400, "This reset link is not valid any more. Ask for a new one.")
    login_fails_email.reset(user.email)
    return session_for(user)  # logged in on this device; every other login is ended


@router.get("/me")
def me(cur: Current = Depends(current)):
    return _profile(cur.user)


@router.patch("/me")
def update_me(body: ProfileIn, cur: Current = Depends(current), db: Session = Depends(get_db)):
    """Your own name and email alert setting."""
    if body.name is not None:
        cur.user.name = " ".join(body.name.split())
    if body.notify_handoffs is not None:
        cur.user.notify_handoffs = body.notify_handoffs
    if body.notify_calls is not None:
        cur.user.notify_calls = body.notify_calls
    db.commit()
    return _profile(cur.user)


@router.post("/password")
def change_password(body: PasswordChangeIn, cur: Current = Depends(current), db: Session = Depends(get_db)):
    """Change your password. Other devices are logged out; this one gets a fresh login."""
    if cur.user.has_password and not verify_password(body.current_password, cur.user.password_hash):
        raise HTTPException(400, "Your current password is not right.")
    passwords.set_password(db, cur.user, body.new_password)
    return session_for(cur.user)
