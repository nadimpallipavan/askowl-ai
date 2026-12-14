"""Insights for a business: what customers ask, what the AI couldn't answer, and money saved."""

import json
import re
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Organization, Ticket
from app.services import evals, rag

_NORMALIZE = re.compile(r"[^a-z0-9$%,. ]+")


def _key(question: str) -> str:
    """Group near-identical questions: 'Is delivery free?' == 'is delivery free'."""
    q = _NORMALIZE.sub(" ", question.lower()).strip(" .,?")
    return re.sub(r"\s+", " ", q)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)  # SQLite returns naive datetimes


def build(db: Session, org: Organization, days: int = 30) -> dict:
    now = datetime.now(UTC)
    since = now - timedelta(days=days)
    rows = db.scalars(
        select(Ticket).where(Ticket.org_id == org.id, Ticket.created_at >= since).order_by(Ticket.id)
    ).all()

    # Daily series (every day in the window, including empty days)
    per_day: dict[str, Counter] = defaultdict(Counter)
    for t in rows:
        per_day[_aware(t.created_at).date().isoformat()][t.status] += 1
    series = []
    for i in range(days - 1, -1, -1):
        d = (now - timedelta(days=i)).date().isoformat()
        c = per_day.get(d, Counter())
        series.append({"date": d, "ai_resolved": c["ai_resolved"], "handed_off": c["handoff"] + c["closed"]})

    channels = Counter(t.channel for t in rows)

    # Knowledge gaps: handed-off questions that were NOT simply "let me talk to a person"
    gaps: dict[str, dict] = {}
    for t in rows:
        q = t.question_en or t.question  # Spanish questions show in English, so they group with English ones
        if t.status == "ai_resolved" or rag.wants_human(t.question) or rag.wants_human(q):
            continue
        k = _key(q)
        g = gaps.setdefault(k, {"question": q, "count": 0, "last_seen": t.created_at, "open": 0})
        g["count"] += 1
        g["open"] += t.status == "handoff"
        if _aware(t.created_at) >= _aware(g["last_seen"]):
            g["last_seen"], g["question"] = t.created_at, q
    gap_list = sorted(gaps.values(), key=lambda g: (-g["count"], -_aware(g["last_seen"]).timestamp()))
    gap_list = gap_list[:25]
    for g in gap_list:
        g["last_seen"] = _aware(g["last_seen"]).isoformat()
        # Documents may have been updated since: flag gaps they now cover
        g["answerable_now"] = bool(g["open"]) and rag.can_answer(db, org, g["question"])

    # Which document sections answer the most questions
    sections = Counter()
    for t in rows:
        if t.status == "ai_resolved":
            src = json.loads(t.sources or "[]")
            if src:
                sections[(src[0]["section"], src[0]["source"])] += 1

    total = len(rows)
    resolved = sum(1 for t in rows if t.status == "ai_resolved")
    cost = evals.cost_model(resolved / total if total else 0.0)
    return {
        "days": days,
        "total": total,
        "ai_resolved": resolved,
        "handed_off": total - resolved,
        "ai_resolution_rate": round(resolved / total, 3) if total else 0.0,
        "estimated_savings": round(resolved * (cost["human_cost_per_call"] - cost["ai_cost_per_call"]), 2),
        "cost": cost,
        "series": series,
        "channels": dict(channels),
        "knowledge_gaps": gap_list,
        "top_sections": [{"section": s, "source": f, "count": n} for (s, f), n in sections.most_common(10)],
    }
