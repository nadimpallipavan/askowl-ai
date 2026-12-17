"""AI use per business per month: counted on every call to Claude (llm.py), priced for AskOwl HQ, and
capped by plan (fair use, plans.ai_limit). Over the cap the assistant still answers, straight from the
business's documents, until the next month."""

import logging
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


def allowed(db: Session, org: Organization) -> bool:
    """May the AI write this business's next reply? False once the month's fair-use cap is reached."""
    limit = plans.ai_limit(org)
    return not limit or this_month(db, org.id)["calls"] < limit


def summary(db: Session, org: Organization) -> dict:
    """For the business's Billing page."""
    used = this_month(db, org.id)["calls"]
    limit = plans.ai_limit(org)
    return {"ai_replies": used, "ai_replies_limit": limit, "ai_over": bool(limit and used >= limit)}
