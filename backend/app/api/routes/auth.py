from html import escape

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import Current, current
from app.core import config
from app.core.ratelimit import Limiter, client_ip, wait_text
from app.core.security import create_token, verify_password
from app.db.models import User
from app.db.session import get_db
from app.schemas import ForgotIn, GoogleSignIn, LoginRequest, PasswordChangeIn, ProfileIn, ResetIn, SignupRequest
from app.services import email, google_auth, hq, orgs, passwords, signup_rules

router = APIRouter(prefix="/api/auth", tags=["auth"])


class VerifyIn(BaseModel):
    token: str = Field(..., min_length=10, max_length=100)


class JoinRequestIn(BaseModel):
    email: str = Field(..., min_length=5, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    name: str = Field("", max_length=100)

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
        "org": {
            "id": user.org.id,
            "name": user.org.name,
            "slug": user.org.slug,
            "email_verified": user.org.email_verified is not False,
        },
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


def _blocked(e: signup_rules.SignupBlockedError):
    raise HTTPException(e.status, str(e)) from e


def send_verify_email(db: Session, user: User) -> None:
    """Email the owner a link to confirm their address (the chat goes live on their website after that)."""
    org = user.org
    token = signup_rules.new_verify_token(org)
    db.commit()
    link = config.app_url(f"verify={token}")
    lines = [
        f"Welcome to {escape(config.BRAND_NAME)}! Please confirm this is your email address.",
        f"Your assistant for <b>{escape(org.name)}</b> answers customers on your website as soon as you do.",
    ]
    html = email.button_message("Confirm your email", lines, "Confirm my email", link,
                                "You're getting this because someone signed up with this address.")
    text = (f"Welcome to {config.BRAND_NAME}! Confirm your email to turn on the assistant for {org.name}:\n{link}\n\n"
            "If you didn't sign up, ignore this email.")
    email.send(user.email, f"Confirm your email for {config.BRAND_NAME}", text, html)


@router.post("/signup", status_code=201)
def signup(body: SignupRequest, request: Request, db: Session = Depends(get_db)):
    """Create a new business account and its owner (after the sign-up rules: signup_rules.py)."""
    try:
        signup_rules.check_signup(db, body.email, body.password, body.website, body.elapsed_ms)
    except signup_rules.SignupBlockedError as e:
        _blocked(e)
    if not _signup_allowed(client_ip(request)):
        raise HTTPException(429, "Too many new accounts from this connection today. Please try again tomorrow.")
    try:
        user = orgs.create_org_with_owner(
            db, body.business_name, body.email, body.password, body.name, source=body.source
        )
    except orgs.EmailTakenError as e:
        raise HTTPException(409, str(e)) from e
    if config.SIGNUP_VERIFY_EMAIL and email.enabled():  # confirm the address first (needs email on the server)
        user.org.email_verified = False
        db.commit()
        try:
            send_verify_email(db, user)
        except Exception:  # noqa: BLE001 - the account still works; they can resend from the dashboard
            import logging

            logging.getLogger(__name__).exception("verification email failed")
    return session_for(user)


@router.post("/verify")
def verify(body: VerifyIn, db: Session = Depends(get_db)):
    """The link in the confirmation email."""
    org = signup_rules.find_by_token(db, body.token)
    if not org:
        raise HTTPException(400, "This link doesn't work any more. Log in and send a new one from your dashboard.")
    org.email_verified, org.verify_token_hash = True, ""
    db.commit()
    return {"verified": True, "business": org.name}


verify_resend = Limiter(3, 60 * 60)


@router.post("/verify/resend")
def verify_resend_email(cur: Current = Depends(current), db: Session = Depends(get_db)):
    if cur.org.email_verified is not False:
        return {"verified": True}
    if not verify_resend.allow(f"org:{cur.org.id}"):
        raise HTTPException(429, "We've sent a few already. Please check your spam folder, or try again in an hour.")
    owner = db.scalar(select(User).where(User.org_id == cur.org.id, User.role == "owner").order_by(User.id)) or cur.user
    send_verify_email(db, owner)
    return {"sent": True, "to": owner.email}


join_ip = Limiter(5, 60 * 60)
join_email = Limiter(2, 24 * 60 * 60)


@router.post("/join-request")
def join_request(body: JoinRequestIn, request: Request, db: Session = Depends(get_db)):
    """Someone from a company that already uses AskOwl asks its owners to invite them. Same reply either way."""
    address = body.email.strip().lower()
    if not join_ip.allow(client_ip(request)) or not join_email.allow(address):
        raise HTTPException(429, "We've already sent your request. The owner will get back to you.")
    org = signup_rules.company_account(db, address)
    if org and email.enabled():
        bosses = db.scalars(select(User).where(User.org_id == org.id, User.role.in_(("owner", "admin")))).all()
        who = escape(body.name.strip() or address)
        lines = [
            f"<b>{who}</b> ({escape(address)}) tried to sign up for {escape(config.BRAND_NAME)} and would like to join "
            f"your account for <b>{escape(org.name)}</b>.",
            "If you know them, invite them from the Team page. If not, you can ignore this email.",
        ]
        html = email.button_message("A colleague wants to join", lines, "Open Team", config.app_url("team"),
                                    "Only you decide who joins your account.")
        for b in bosses:
            email.send(b.email, f"{body.name.strip() or address} wants to join your AskOwl account",
                       f"{body.name.strip() or address} ({address}) would like to join your account. "
                       f"Invite them from Team: {config.app_url('team')}", html)
    return {"sent": True}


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
    try:
        signup_rules.check_signup(db, claims["email"], None)  # Google confirmed the email itself
    except signup_rules.SignupBlockedError as e:
        _blocked(e)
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
