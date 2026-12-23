"""Plans: what each business pays for, what it can use, and whether its assistant is answering.

- New businesses start a free trial (TRIAL_DAYS, 14 by default) with everything in Growth and 30 phone
  minutes. No card needed.
- Paid plans: Starter, Growth, Pro, monthly or yearly (yearly = 2 months free). Billing is in billing.py.
- Businesses that signed up before plans existed keep "Early access": everything, no limits.
- If billing isn't set up on the server (no Stripe key), nobody is ever locked out: trials don't end.

The assistant stops answering customers (chat and phone) when a trial has ended without a plan, when a
plan was cancelled and its paid time ran out, or when a payment has failed for more than GRACE_DAYS.
The dashboard keeps working, so the business can choose a plan and carry on where it left off.
During the trial the owner can add 1 team member (2 logins in total).
"""

from datetime import UTC, datetime, timedelta

from fastapi import Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import config
from app.db.models import Invite, Organization, User

GRACE_DAYS = 7  # a failed payment keeps the assistant answering this long
FEATURE_NAMES = {
    "connections": "Slack, Zapier and webhook connections",
    "invoices": "Invoice checks",
    "research": "The research assistant",
    "api": "The developer API",
}

PLANS: dict[str, dict] = {
    "starter": {
        "name": "Starter",
        "monthly": 19,
        "yearly": 190,
        "minutes": 100,
        "ai": 3000,  # AI-written replies a month (fair use); then answers come straight from documents
        "seats": 3,
        "pages": 25,
        "numbers": 1,
        "features": set(),
        "blurb": "For a single location getting started.",
        "points": [
            "Website chat with your logo and colours, unlimited conversations",
            "A local phone number, included",
            "100 phone minutes a month",
            "3,000 natural AI replies a month",
            "Online booking and calendar sync",
            "English and Spanish",
            "Spam call protection and office hours",
            "Import up to 25 website pages",
            "3 team members",
        ],
    },
    "growth": {
        "name": "Growth",
        "monthly": 49,
        "yearly": 490,
        "minutes": 500,
        "ai": 15000,  # AI-written replies a month (fair use); then answers come straight from documents
        "seats": None,
        "pages": 50,
        "numbers": 1,
        "features": {"connections", "api"},
        "blurb": "For busy front desks and growing teams.",
        "points": [
            "Everything in Starter",
            "500 phone minutes a month",
            "15,000 natural AI replies a month",
            "Slack, Zapier and webhook connections",
            "Developer API and tools the AI can use (MCP)",
            "Import up to 50 website pages",
            "Unlimited team members",
        ],
    },
    "pro": {
        "name": "Pro",
        "monthly": 99,
        "yearly": 990,
        "minutes": 1200,
        "ai": 50000,  # AI-written replies a month (fair use); then answers come straight from documents
        "seats": None,
        "pages": 50,
        "numbers": 3,
        "features": {"connections", "api", "invoices", "research"},
        "blurb": "For multi-location businesses and heavy phone use.",
        "points": [
            "Everything in Growth",
            "1,200 phone minutes a month",
            "50,000 natural AI replies a month",
            "Up to 3 local phone numbers",
            "Invoice checks against your contracts",
            "Research assistant with sources",
            "Setup help from a real person",
        ],
    },
}
TRIAL = {"name": "Free trial", "minutes": 30, "ai": 300, "seats": 2, "pages": 50, "numbers": 1,
         "features": {"connections", "api"}}  # fmt: skip
EARLY = {"name": "Early access", "minutes": None, "ai": None, "seats": None, "pages": 200, "numbers": 1,
         "features": set(FEATURE_NAMES)}  # fmt: skip
ORDER = ["starter", "growth", "pro"]


def _now() -> datetime:
    return datetime.now(UTC)


def _aware(dt: datetime | None) -> datetime | None:
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=UTC)


def billing_on() -> bool:
    return bool(config.STRIPE_SECRET_KEY)


def start_trial(org: Organization) -> None:
    org.plan = "trial"
    org.trial_ends_at = _now() + timedelta(days=config.TRIAL_DAYS)


def ended(org: Organization) -> bool:
    """The trial or paid time is over without a plan: the assistant is paused until one is chosen."""
    if not billing_on():  # nothing to pay with: never lock anyone out
        return False
    now = _now()
    if org.plan in PLANS and org.subscription_status in ("active", "past_due", "canceled"):
        end = _aware(org.current_period_end)
        if org.subscription_status == "canceled":
            return not (end and end > now)
        if org.subscription_status == "past_due":
            return not (end is None or end + timedelta(days=GRACE_DAYS) > now)
        return False
    if org.plan == "trial" or org.plan in PLANS:
        trial_end = _aware(org.trial_ends_at)
        return bool(trial_end and trial_end <= now)
    return False


def on_trial(org: Organization) -> bool:
    """Using trial allowances right now (a trial, or a plan chosen but not paid yet)."""
    return limits(org) is TRIAL


def shows_branding(org: Organization) -> bool:
    """"Powered by AskOwl AI" under every chat, on every plan. The business's own name and logo sit on top."""
    return True


def paid(org: Organization) -> bool:
    """The assistant is on: trial, paid plan or early access (not ended)."""
    return not ended(org)


def limits(org: Organization) -> dict:
    """What this business can use right now."""
    if org.plan in PLANS and org.subscription_status in ("active", "past_due", "canceled"):
        return PLANS[org.plan]
    if org.plan == "trial":
        return TRIAL
    if org.plan in PLANS:  # plan chosen but not paid yet: trial allowances until it is
        return TRIAL
    return EARLY


def state(org: Organization) -> dict:
    """Where the business stands: plan, status, days left, and whether the assistant answers customers."""
    now = _now()
    period_end = _aware(org.current_period_end)
    trial_end = _aware(org.trial_ends_at)
    status, answering, days_left = "active", True, None
    if org.plan in PLANS and org.subscription_status in ("active", "past_due", "canceled"):
        status = org.subscription_status
        if status == "canceled":
            answering = bool(period_end and period_end > now)
        if status == "past_due":
            answering = bool(period_end is None or period_end + timedelta(days=GRACE_DAYS) > now)
        if period_end:
            days_left = max(0, (period_end - now).days)
    elif org.plan == "trial" or org.plan in PLANS:
        status = "trial"
        if trial_end:
            days_left = max(0, -(-int((trial_end - now).total_seconds()) // 86400))  # rounded up
            if trial_end <= now:
                status, answering = "trial_ended", False
    else:
        status = "early_access"
    answering = not ended(org)
    lim = limits(org)
    return {
        "plan": org.plan if org.plan in PLANS or org.plan == "trial" else "early_access",
        "plan_name": PLANS[org.plan]["name"] if org.plan in PLANS else lim["name"],
        "status": status,
        "answering": answering,
        "days_left": days_left,
        "trial_ends_at": trial_end.isoformat() if trial_end else None,
        "period_end": period_end.isoformat() if period_end else None,
        "interval": org.billing_interval or "",
        "billing_on": billing_on(),
        "limits": {
            "minutes": lim["minutes"],
            "seats": lim["seats"],
            "pages": lim["pages"],
            "numbers": lim["numbers"],
            "features": sorted(lim["features"]),
        },
    }


def paused_since(org: Organization) -> datetime | None:
    """When the assistant stopped answering customers, or None while it answers."""
    if paid(org):
        return None
    if org.plan in PLANS and org.subscription_status == "canceled":
        return _aware(org.current_period_end) or _now()
    if org.plan in PLANS and org.subscription_status == "past_due":
        end = _aware(org.current_period_end)
        return end + timedelta(days=GRACE_DAYS) if end else _now()
    return _aware(org.trial_ends_at) or _now()


def answering(org: Organization) -> bool:
    """The assistant answers customers: on a plan (or trial), and the owner confirmed their email."""
    return paid(org) and getattr(org, "email_verified", True) is not False


def included_minutes(org: Organization) -> int | None:
    return limits(org)["minutes"]


def phone_limit(org: Organization) -> int:
    """The month's phone-minute cap: the plan's minutes, or the business's own lower limit (a budget).
    0 = no cap (early access with no limit set). Extra minutes aren't sold yet, so a plan is never exceeded."""
    included = included_minutes(org)
    own = org.voice_minutes_limit or 0
    if included is None:
        return own
    return min(own, included) if own else included


def ai_limit(org: Organization) -> int:
    """AI-written replies included a month (fair use). 0 = no cap (early access). After the cap the
    assistant keeps answering, straight from the documents, until the next month."""
    return limits(org).get("ai") or 0


def has(org: Organization, feature: str) -> bool:
    return feature in limits(org)["features"]


def cheapest_with(feature: str) -> str:
    return next((PLANS[p]["name"] for p in ORDER if feature in PLANS[p]["features"]), "Pro")


def require(feature: str):
    """Route dependency: 402 with a clear upgrade message when the plan doesn't include the feature."""
    from app.api.deps import Current, current

    def check(cur: Current = Depends(current)) -> Current:
        if not has(cur.org, feature):
            raise HTTPException(
                402,
                f"{FEATURE_NAMES.get(feature, 'This feature')} is part of the {cheapest_with(feature)} plan. "
                "Choose a plan in Billing to turn it on.",
            )
        return cur

    return check


def seats_used(db: Session, org: Organization) -> int:
    users = db.scalar(select(func.count(User.id)).where(User.org_id == org.id)) or 0
    invites = db.scalar(select(func.count(Invite.id)).where(Invite.org_id == org.id, Invite.expires_at > _now()))
    return users + (invites or 0)


def check_seat(db: Session, org: Organization) -> None:
    seats = limits(org)["seats"]
    if seats is not None and seats_used(db, org) >= seats:
        if limits(org) is TRIAL:
            raise HTTPException(
                402, "The free trial includes 1 team member besides you. Choose a plan in Billing to add more people."
            )
        raise HTTPException(
            402, f"Your plan includes {seats} team members. Choose Growth or Pro in Billing for unlimited members."
        )


def max_pages(org: Organization, asked: int) -> int:
    return max(1, min(asked, limits(org)["pages"]))


def catalog() -> list[dict]:
    return [
        {
            "id": p,
            "name": PLANS[p]["name"],
            "monthly": PLANS[p]["monthly"],
            "yearly": PLANS[p]["yearly"],
            "minutes": PLANS[p]["minutes"],
            "seats": PLANS[p]["seats"],
            "pages": PLANS[p]["pages"],
            "numbers": PLANS[p]["numbers"],
            "blurb": PLANS[p]["blurb"],
            "points": PLANS[p]["points"],
            "popular": p == "growth",
        }
        for p in ORDER
    ]
