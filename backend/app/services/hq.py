"""AskOwl HQ: the server owner's view of every business (PLATFORM_ADMINS).

Business-level facts only: plan, status, sign-up date, team size, document and conversation counts,
phone minutes and numbers. It never shows the content of customers' conversations or documents.
"""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import config
from app.db.models import Document, MetricSnapshot, Organization, PhoneNumber, Ticket, ToolServer, User, VoiceCall
from app.services import email, llm, numbers, plans, semantic, translate, usage
from app.version import VERSION

log = logging.getLogger(__name__)
STARTED = datetime.now(UTC)  # when this server process started (platform health)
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
            .where(VoiceCall.started_at >= month, VoiceCall.provider != "test")
            .group_by(VoiceCall.org_id)
        ).all()
    )
    last = dict(db.execute(select(Ticket.org_id, func.max(Ticket.created_at)).group_by(Ticket.org_id)).all())
    live = _counts(db, Ticket.org_id, Ticket.channel.in_(("web", "voice", "api")))  # real customers, not Try it
    calls = _counts(db, VoiceCall.org_id, VoiceCall.provider != "test")
    ai = usage.by_business(db)
    tried = _counts(db, Ticket.org_id, Ticket.channel == "playground")
    waiting = _counts(db, Ticket.org_id, Ticket.status == "handoff", Ticket.channel != "playground")
    stale = _counts(db, Ticket.org_id, Ticket.status == "handoff", Ticket.channel != "playground",
                    Ticket.created_at < now - timedelta(days=1))  # fmt: skip
    tool_errors: dict[int, int] = {}
    servers = select(ToolServer.org_id, ToolServer.last_status).where(ToolServer.active.is_(True))
    for org_id, status in db.execute(servers):
        if (status or "").startswith("Error"):
            tool_errors[org_id] = tool_errors.get(org_id, 0) + 1
    rate = config.VOICE_COST_PER_MINUTE.get("telnyx", 0.015)
    owners: dict[int, str] = {}
    for org_id, addr in db.execute(select(User.org_id, User.email).where(User.role == "owner").order_by(User.id)):
        owners.setdefault(org_id, addr)

    q = (query or "").strip().lower()
    out = []
    for org in db.scalars(select(Organization).order_by(Organization.created_at.desc())):
        st = plans.state(org)
        row = {
            "id": org.id,
            "name": org.name,
            "slug": org.slug,
            "source": org.signup_source or "",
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
            "trial_ends_at": _aware(org.trial_ends_at).isoformat() if org.trial_ends_at else None,
            "went_live": bool(live.get(org.id) or calls.get(org.id)),
            "ai_replies_month": ai.get(org.id, {}).get("calls", 0),
            "ai_limit": plans.ai_limit(org),
            "ai_cost_month": round(ai.get(org.id, {}).get("cost", 0.0), 4),
            "email_verified": bool(org.email_verified),
            "widget_host": org.widget_seen_host or "",
            "widget_seen_at": _aware(org.widget_seen_at).isoformat() if org.widget_seen_at else None,
            "tried": tried.get(org.id, 0) > 0,
            "waiting": waiting.get(org.id, 0),
            "waiting_over_day": stale.get(org.id, 0),
            "tool_errors": tool_errors.get(org.id, 0),
        }
        row.update(_health(row))
        # What this business costs AskOwl this month (AI + phone minutes + numbers), and what's left over.
        phone_cost = row["minutes_month"] * rate + row["numbers"] * 1.0
        row["cost_month"] = round(row["ai_cost_month"] + phone_cost, 4)
        row["profit_month"] = round(row["monthly_value"] - row["cost_month"], 4)
        if q and q not in f"{row['name']} {row['slug']} {row['owner']}".lower():
            continue
        if status and row["status"] != status:
            continue
        out.append(row)
    return out


SETUP_STEPS = (("email_verified", "Email confirmed"), ("documents", "Knowledge added"), ("tried", "Answers checked"),
               ("widget_host", "Chat on their website"), ("went_live", "Real customers"))  # fmt: skip


def _health(r: dict) -> dict:
    """Is this business set up, and is AskOwl working well for it? One plain verdict plus the reasons."""
    steps = [{"key": k, "label": label, "done": bool(r.get(k))} for k, label in SETUP_STEPS]
    done = sum(s["done"] for s in steps)
    problems = []
    if not r["answering"]:
        problems.append("Assistant paused (trial ended or plan inactive)")
    if r["tool_errors"]:
        problems.append(f"{r['tool_errors']} connected tool server{'s' if r['tool_errors'] > 1 else ''} failing")
    if r["waiting_over_day"]:
        problems.append(f"{r['waiting_over_day']} customer question{'s' if r['waiting_over_day'] > 1 else ''} "
                        "waiting over a day")  # fmt: skip
    rate = r["solved_30d"] / r["conversations_30d"] if r["conversations_30d"] else None
    if rate is not None and r["conversations_30d"] >= 10 and rate < 0.5:
        problems.append(f"AI solves only {round(rate * 100)}%: their documents are missing answers")
    if r["widget_seen_at"]:
        quiet = (_now() - datetime.fromisoformat(r["widget_seen_at"])).days
        if quiet >= 7:
            problems.append(f"Chat not seen on their website for {quiet} days (removed?)")
    if problems:
        verdict = "problem"
    elif done == len(steps):
        verdict = "working"
    elif done <= 2:
        verdict = "not_started"
    else:
        verdict = "setting_up"
    nxt = next((s["label"] for s in steps if not s["done"]), "")
    return {"steps": steps, "steps_done": done, "verdict": verdict, "problems": problems, "next_step": nxt,
            "solve_rate": round(rate, 3) if rate is not None else None}  # fmt: skip


def _billing_mode() -> str:
    if not plans.billing_on():
        return "off"
    return "test" if config.STRIPE_SECRET_KEY.startswith(("sk_test", "rk_test")) else "live"


def _sources(rows: list[dict]) -> list[dict]:
    """Where sign-ups came from (a customer's chat link, an ad, ...) and how many now pay."""
    out: dict[str, dict] = {}
    for r in rows:
        key = r.get("source") or "direct"
        if key.startswith("chat-"):
            key = "AskOwl link on a customer's chat"
        d = out.setdefault(key, {"source": key, "signups": 0, "paying": 0})
        d["signups"] += 1
        d["paying"] += 1 if r.get("status") in ("active", "past_due") else 0
    return sorted(out.values(), key=lambda x: -x["signups"])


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
        "ai_cost_month": round(sum(r["ai_cost_month"] for r in rows), 4),
        "ai_replies_month": sum(r["ai_replies_month"] for r in rows),
        "trial_ai_spend": round(usage.trial_spend(db, fresh=True), 4),  # all free trials, this month
        "trial_ai_budget": config.TRIAL_AI_BUDGET,
        "sources": _sources(rows),
        "health_counts": {v: sum(1 for r in rows if r["verdict"] == v)
                          for v in ("working", "setting_up", "not_started", "problem")},  # fmt: skip
        "profit_month": round(mrr - sum(r["cost_month"] for r in rows), 2),
        "signups": [{"date": d.isoformat(), "count": per_day[d]} for d in days],
        "billing": _billing_mode(),
        "numbers_on": numbers.enabled(),
        "arr": round(mrr * 12, 2),
        "funnel": funnel(rows),
        "attention": attention(rows, now),
        "recent": [_brief(r) for r in rows[:6]],
        "trend": trend(db),
        "health": health(db, now),
    }


def _brief(r: dict) -> dict:
    keys = ("id", "name", "owner", "created_at", "plan_name", "status", "status_name", "documents", "went_live")
    return {k: r[k] for k in keys}


def funnel(rows: list[dict]) -> list[dict]:
    """Where businesses get to: signed up → added knowledge → real customers used it → chose a plan."""
    steps = [
        ("Signed up", lambda r: True),
        ("Added knowledge", lambda r: r["documents"] > 0),
        ("Went live", lambda r: r["went_live"]),
        ("Paying", lambda r: r["status"] in ("active", "past_due")),
    ]
    first = len(rows) or 1
    return [
        {"step": n, "count": c, "share": round(c / first, 3)} for n, f in steps for c in [sum(1 for r in rows if f(r))]
    ]


def attention(rows: list[dict], now: datetime) -> list[dict]:
    """Businesses worth a personal email today, most urgent first."""
    out = []
    for r in rows:
        created = datetime.fromisoformat(r["created_at"]) if r["created_at"] else now
        if r["ai_cost_month"] >= config.AI_COST_ALERT:
            out.append(
                (
                    0,
                    r,
                    f"AI cost ${r['ai_cost_month']:.2f} this month",
                    f"{r['ai_replies_month']:,} AI repl{'y' if r['ai_replies_month'] == 1 else 'ies'}. "
                    "Check it's real customer use, not a loop or abuse.",
                )
            )
        elif r["tool_errors"] or r["waiting_over_day"]:
            out.append((1, r, "Something isn't working", "; ".join(r["problems"][:2]) + "."))
        elif r["status"] == "past_due":
            out.append((0, r, "Payment failed", "Their card was declined. Stripe retries; a quick email helps."))
        elif r["status"] == "trial_ended":
            out.append((1, r, "Trial ended, no plan", "Assistant is paused. Ask what stopped them."))
        elif r["status"] == "trial" and r["days_left"] is not None and r["days_left"] <= 3:
            out.append(
                (
                    2,
                    r,
                    f"Trial ends in {r['days_left']} day{'s' if r['days_left'] != 1 else ''}",
                    "Good moment to offer help choosing a plan.",
                )
            )
        elif r["documents"] == 0 and now - created > timedelta(days=2) and r["status"] != "early_access":
            out.append((3, r, "Never added knowledge", "Signed up but the assistant knows nothing yet."))
        elif not r["email_verified"] and now - created > timedelta(days=1):
            out.append((3, r, "Email not confirmed", "The assistant won't answer until they click the emailed link."))
        elif r["documents"] and not r["went_live"] and now - created > timedelta(days=5) and r["status"] == "trial":
            out.append((4, r, "Not live yet", "Has documents but no website chat or calls."))
    out.sort(key=lambda x: (x[0], -x[1].get("ai_cost_month", 0), x[1]["created_at"] or ""))  # costliest first
    return [{**_brief(r), "reason": reason, "hint": hint} for _, r, reason, hint in out[:12]]


def snapshot(db: Session, now: datetime | None = None) -> None:
    """Record today's numbers (called hourly; the last write of the day wins)."""
    now = now or _now()
    rows = businesses(db)
    day = now.date().isoformat()
    row = db.get(MetricSnapshot, day) or MetricSnapshot(day=day)
    row.businesses = len(rows)
    row.paying = sum(1 for r in rows if r["status"] in ("active", "past_due"))
    row.trials = sum(1 for r in rows if r["status"] == "trial")
    row.mrr = round(sum(r["monthly_value"] for r in rows), 2)
    row.updated_at = now
    db.merge(row)
    db.commit()


def trend(db: Session, days: int = 90) -> list[dict]:
    snapshot(db)  # today's point is always current
    since = (_now() - timedelta(days=days)).date().isoformat()
    q = select(MetricSnapshot).where(MetricSnapshot.day >= since).order_by(MetricSnapshot.day)
    return [
        {"day": s.day, "businesses": s.businesses, "paying": s.paying, "trials": s.trials, "mrr": s.mrr}
        for s in db.scalars(q)
    ]


def health(db: Session, now: datetime) -> dict:
    since = now - timedelta(days=1)
    return {
        "version": VERSION,
        "environment": config.APP_ENV,
        "up_since": STARTED.isoformat(),
        "billing": _billing_mode(),
        "phone_numbers": "on" if numbers.enabled() else "off",
        "email": "on" if email.enabled() else "off",
        "search": "meaning + keywords" if semantic.status() == "on" else "keywords",
        "answers": f"AI ({config.ANTHROPIC_MODEL if config.LLM_PROVIDER == 'anthropic' else config.OPENAI_MODEL})"
        if llm.configured()
        else "document text (AI off)",
        "spanish": translate.status()["engine"],
        "documents": db.scalar(select(func.count(Document.id))) or 0,
        "conversations_24h": db.scalar(select(func.count(Ticket.id)).where(Ticket.created_at >= since)) or 0,
        "calls_24h": db.scalar(
            select(func.count(VoiceCall.id)).where(VoiceCall.started_at >= since, VoiceCall.provider != "test")
        )
        or 0,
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
