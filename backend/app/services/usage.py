"""AI use per business per month: counted on every call to Claude (llm.py), priced for AskOwl HQ, and
capped by plan (fair use, plans.ai_limit). Over the cap the assistant still answers, straight from the
business's documents, until the next month."""

import logging
import time
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import config
from app.db import session as db_session
from app.db.models import AiUsage, Organization
from app.services import plans

log = logging.getLogger(__name__)


def month_key(now: datetime | None = None) -> str:
    return (now or datetime.now(UTC)).strftime("%Y-%m")


def cost(input_tokens: int, output_tokens: int) -> float:
    """US dollars, at AI_PRICE_INPUT / AI_PRICE_OUTPUT per million tokens."""
    return (input_tokens * config.AI_PRICE_INPUT + output_tokens * config.AI_PRICE_OUTPUT) / 1_000_000


def record(org_id: int, input_tokens: int, output_tokens: int) -> None:
    """Add one AI call to this month's row (safe with several workers: an atomic UPDATE, else INSERT)."""
    month, now = month_key(), datetime.now(UTC)
    values = dict(
        calls=AiUsage.calls + 1,
        input_tokens=AiUsage.input_tokens + int(input_tokens or 0),
        output_tokens=AiUsage.output_tokens + int(output_tokens or 0),
        updated_at=now,
    )
    with db_session.SessionLocal() as db:
        stmt = update(AiUsage).where(AiUsage.org_id == org_id, AiUsage.month == month).values(**values)
        if db.execute(stmt).rowcount:
            db.commit()
            return
        try:
            db.add(
                AiUsage(
                    org_id=org_id,
                    month=month,
                    calls=1,
                    input_tokens=int(input_tokens or 0),
                    output_tokens=int(output_tokens or 0),
                    updated_at=now,
                )
            )
            db.commit()
        except IntegrityError:  # another worker created the row first
            db.rollback()
            db.execute(stmt)
            db.commit()


def this_month(db: Session, org_id: int) -> dict:
    row = db.scalar(select(AiUsage).where(AiUsage.org_id == org_id, AiUsage.month == month_key()))
    calls, tin, tout = (row.calls, row.input_tokens, row.output_tokens) if row else (0, 0, 0)
    return {"calls": calls, "input_tokens": tin, "output_tokens": tout, "cost": round(cost(tin, tout), 4)}


def by_business(db: Session, month: str | None = None) -> dict[int, dict]:
    """{org_id: {"calls", "cost"}} for HQ."""
    rows = db.scalars(select(AiUsage).where(AiUsage.month == (month or month_key())))
    return {r.org_id: {"calls": r.calls, "cost": round(cost(r.input_tokens, r.output_tokens), 4)} for r in rows}


_trial_cache: dict = {"at": 0.0, "month": "", "spend": 0.0}


def trial_spend(db: Session, fresh: bool = False) -> float:
    """This month's AI cost (US dollars) of every business now on a free trial, together. Worked out at most
    once a minute per server worker (it's a budget, not an invoice)."""
    month = month_key()
    if not fresh and _trial_cache["month"] == month and time.monotonic() - _trial_cache["at"] < 60:
        return _trial_cache["spend"]
    rows = db.execute(
        select(AiUsage, Organization)
        .join(Organization, Organization.id == AiUsage.org_id)
        .where(AiUsage.month == month)
    ).all()
    spend = sum(cost(u.input_tokens, u.output_tokens) for u, o in rows if plans.on_trial(o))
    _trial_cache.update(at=time.monotonic(), month=month, spend=spend)
    return spend


def trial_over_budget(db: Session, org: Organization) -> bool:
    """A trial business, and all trials together used this month's TRIAL_AI_BUDGET."""
    return plans.on_trial(org) and plans.billing_on() and trial_spend(db) >= config.TRIAL_AI_BUDGET


def allowed(db: Session, org: Organization) -> bool:
    """May the AI write this business's next reply? False once the month's fair-use cap is reached, or
    when all free trials together used this month's AI budget (protects against sign-up floods)."""
    if trial_over_budget(db, org):
        return False
    limit = plans.ai_limit(org)
    return not limit or this_month(db, org.id)["calls"] < limit


def summary(db: Session, org: Organization) -> dict:
    """For the business's Billing page."""
    used = this_month(db, org.id)["calls"]
    limit = plans.ai_limit(org)
    return {
        "ai_replies": used,
        "ai_replies_limit": limit,
        "ai_over": bool(limit and used >= limit),
    }
