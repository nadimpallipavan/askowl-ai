"""AskOwl HQ: the server owner's view of every business (PLATFORM_ADMINS).

Business-level facts only: plan, status, sign-up date, team size, document and conversation counts,
phone minutes and numbers. It never shows the content of customers' conversations or documents.
"""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import config
from app.db.models import Document, Organization, PhoneNumber, Ticket, User, VoiceCall
from app.services import numbers, plans

log = logging.getLogger(__name__)
STATUS_NAMES = {
    "trial": "On trial",
    "trial_ended": "Trial ended",
    "active": "Paying",
    "past_due": "Payment failed",
    "canceled": "Cancelled",
    "early_access": "Early access",
}


class HQError(Exception):
    """Safe to show."""


def is_admin(user: User) -> bool:
    return bool(user and user.email and user.email.lower() in config.PLATFORM_ADMINS)


def _now() -> datetime:
    return datetime.now(UTC)


def _month_start(now: datetime) -> datetime:
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _aware(dt: datetime | None) -> datetime | None:
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=UTC)


def _counts(db: Session, column, *where) -> dict[int, int]:
    q = select(column, func.count()).group_by(column)
    for w in where:
        q = q.where(w)
    return {k: int(v) for k, v in db.execute(q).all()}


def monthly_value(org: Organization, st: dict) -> float:
    """What the business pays per month (yearly plans spread over 12 months); 0 unless it's paying."""
    if st["status"] not in ("active", "past_due") or org.plan not in plans.PLANS:
        return 0.0
    p = plans.PLANS[org.plan]
    return round(p["yearly"] / 12, 2) if org.billing_interval == "year" else float(p["monthly"])


def businesses(db: Session, query: str = "", status: str = "") -> list[dict]:
    now = _now()
    since = now - timedelta(days=30)
    month = _month_start(now)
    users = _counts(db, User.org_id)
    docs = _counts(db, Document.org_id)
    convs = _counts(db, Ticket.org_id, Ticket.created_at >= since)
    solved = _counts(db, Ticket.org_id, Ticket.created_at >= since, Ticket.status == "ai_resolved")
    lines = _counts(db, PhoneNumber.org_id, PhoneNumber.status == "active")
    seconds = dict(
        db.execute(
            select(VoiceCall.org_id, func.coalesce(func.sum(VoiceCall.duration_seconds), 0))
            .where(VoiceCall.started_at >= month)
            .group_by(VoiceCall.org_id)
        ).all()
    )
    last = dict(db.execute(select(Ticket.org_id, func.max(Ticket.created_at)).group_by(Ticket.org_id)).all())
    owners: dict[int, str] = {}
    for org_id, email in db.execute(select(User.org_id, User.email).where(User.role == "owner").order_by(User.id)):
        owners.setdefault(org_id, email)

    q = (query or "").strip().lower()
    out = []
    for org in db.scalars(select(Organization).order_by(Organization.created_at.desc())):
        st = plans.state(org)
        row = {
            "id": org.id,
            "name": org.name,
            "slug": org.slug,
            "owner": owners.get(org.id, ""),
            "created_at": _aware(org.created_at).isoformat() if org.created_at else None,
            "plan": st["plan"],
            "plan_name": st["plan_name"],
            "status": st["status"],
            "status_name": STATUS_NAMES.get(st["status"], st["status"]),
            "answering": st["answering"],
            "days_left": st["days_left"],
            "interval": org.billing_interval or "",
            "monthly_value": monthly_value(org, st),
            "has_subscription": bool(org.stripe_subscription_id),
            "users": users.get(org.id, 0),
            "documents": docs.get(org.id, 0),
            "conversations_30d": convs.get(org.id, 0),
            "solved_30d": solved.get(org.id, 0),
            "minutes_month": round(int(seconds.get(org.id, 0) or 0) / 60),
            "numbers": lines.get(org.id, 0),
            "last_activity": _aware(last[org.id]).isoformat() if last.get(org.id) else None,
        }
        if q and q not in f"{row['name']} {row['slug']} {row['owner']}".lower():
            continue
        if status and row["status"] != status:
            continue
        out.append(row)
    return out


def _billing_mode() -> str:
    if not plans.billing_on():
        return "off"
    return "test" if config.STRIPE_SECRET_KEY.startswith(("sk_test", "rk_test")) else "live"


def summary(db: Session) -> dict:
    now = _now()
    rows = businesses(db)
    by_status: dict[str, int] = {}
    by_plan: dict[str, int] = {}
    for r in rows:
        by_status[r["status"]] = by_status.get(r["status"], 0) + 1
        if r["status"] in ("active", "past_due"):
            by_plan[r["plan_name"]] = by_plan.get(r["plan_name"], 0) + 1
    created = [datetime.fromisoformat(r["created_at"]) for r in rows if r["created_at"]]
    days = [(now - timedelta(days=i)).date() for i in range(29, -1, -1)]
    per_day = {d: 0 for d in days}
    for c in created:
        if c.date() in per_day:
            per_day[c.date()] += 1
    minutes = sum(r["minutes_month"] for r in rows)
    lines = sum(r["numbers"] for r in rows)
    rate = config.VOICE_COST_PER_MINUTE.get("telnyx", 0.015)
    mrr = round(sum(r["monthly_value"] for r in rows), 2)
    trials = by_status.get("trial", 0)
    ended = by_status.get("trial_ended", 0)
    paying = by_status.get("active", 0) + by_status.get("past_due", 0)
    return {
        "businesses": len(rows),
        "new_7d": sum(1 for c in created if c >= now - timedelta(days=7)),
        "new_30d": sum(1 for c in created if c >= now - timedelta(days=30)),
        "by_status": [{"status": k, "name": STATUS_NAMES.get(k, k), "count": v} for k, v in sorted(by_status.items())],
        "by_plan": [{"plan": k, "count": v} for k, v in sorted(by_plan.items())],
        "paying": paying,
        "trials": trials,
        "conversion": round(paying / (paying + ended), 3) if paying + ended else None,
        "mrr": mrr,
        "users": db.scalar(select(func.count(User.id))) or 0,
        "conversations_30d": sum(r["conversations_30d"] for r in rows),
        "solved_30d": sum(r["solved_30d"] for r in rows),
        "minutes_month": minutes,
        "numbers": lines,
        "phone_cost_month": round(minutes * rate + lines * 1.0, 2),
        "signups": [{"date": d.isoformat(), "count": per_day[d]} for d in days],
        "billing": _billing_mode(),
        "numbers_on": numbers.enabled(),
    }


def extend_trial(db: Session, org_id: int, days: int, by: User) -> Organization:
    org = db.get(Organization, org_id)
    if not org:
        raise HQError("No such business.")
    if org.stripe_subscription_id and org.subscription_status in ("active", "past_due"):
        raise HQError("This business pays through Stripe; change its subscription in Stripe instead.")
    if not 1 <= days <= 60:
        raise HQError("Extend by 1 to 60 days.")
    base = max(_aware(org.trial_ends_at) or _now(), _now())
    org.plan, org.trial_ends_at = "trial", base + timedelta(days=days)
    db.commit()
    log.warning("HQ: %s extended the trial of org %s by %s days", by.email, org.id, days)
    return org


def set_free(db: Session, org_id: int, free: bool, by: User) -> Organization:
    """Give a business free early access (everything, no limits), or take it back (back to a trial)."""
    org = db.get(Organization, org_id)
    if not org:
        raise HQError("No such business.")
    if org.stripe_subscription_id and org.subscription_status in ("active", "past_due"):
        raise HQError("This business pays through Stripe; cancel its subscription in Stripe first.")
    if free:
        org.plan = "early_access"
    else:
        plans.start_trial(org)
    db.commit()
    log.warning("HQ: %s set org %s to %s", by.email, org.id, org.plan)
    return org
