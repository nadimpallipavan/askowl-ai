"""Evaluation engine: each business keeps its own test questions and gets a report card.

- accuracy:           share of test questions answered correctly (or correctly handed off)
- hallucination_rate: share of AI answers containing words not supported by the retrieved documents
- ai_resolution_rate: share of questions the AI answered without a human
- cost:               AI vs human cost per call (assumptions in config, editable per deployment)
"""

import json
import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import config
from app.db.models import EvalCase, EvalRun, Organization
from app.services import llm, rag

_STOP = set(
    "the a an and or of to in on for is are be with your you our we it this that at by from as "
    "if can will has have not no yes do does please it's i'm i'll so then than also into out up "
    "about there their them they its was were been being which what when where who how".split()
)


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9$.%]+", text.lower()) if w not in _STOP and len(w) > 2]


def grounding_score(answer: str, context: str) -> float:
    words = _words(answer)
    if not words:
        return 1.0
    ctx = set(_words(context))
    return sum(1 for w in words if w.strip(".") in ctx or w in ctx) / len(words)


def cost_model(ai_resolution_rate: float) -> dict:
    ai_call = config.AI_COST_PER_MINUTE * config.AVG_CALL_MINUTES
    human_call = config.HUMAN_HOURLY_COST / config.HUMAN_CALLS_PER_HOUR
    blended = ai_resolution_rate * ai_call + (1 - ai_resolution_rate) * (ai_call + human_call)
    return {
        "ai_cost_per_call": round(ai_call, 2),
        "human_cost_per_call": round(human_call, 2),
        "blended_cost_per_call": round(blended, 2),
        "savings_per_call": round(human_call - blended, 2),
        "savings_pct": round((human_call - blended) / human_call, 3) if human_call else 0.0,
    }


def case_to_dict(c: EvalCase) -> dict:
    return {
        "id": c.id,
        "question": c.question,
        "expected_keywords": json.loads(c.expected_keywords or "[]"),
        "should_handoff": c.should_handoff,
    }


def run(db: Session, org: Organization) -> dict:
    cases = db.scalars(select(EvalCase).where(EvalCase.org_id == org.id).order_by(EvalCase.id)).all()
    rows, answered, ungrounded = [], 0, 0
    for c in cases:
        a = rag.answer(db, org, c.question)
        keywords = json.loads(c.expected_keywords or "[]")
        if c.should_handoff:
            correct = a.handoff
            reason = "correctly handed off" if correct else "should have handed off"
        else:
            missing = [k for k in keywords if k.lower() not in a.answer.lower()]
            correct = not a.handoff and not missing
            reason = "ok" if correct else ("handed off" if a.handoff else f"missing: {', '.join(missing)}")
        grounded = None
        if not a.handoff:
            answered += 1
            grounded = grounding_score(a.answer, a.context) >= 0.8
            ungrounded += 0 if grounded else 1
        rows.append(
            {
                "case_id": c.id,
                "question": c.question,
                "answer": a.answer,
                "handoff": a.handoff,
                "confidence": round(a.confidence, 3),
                "correct": correct,
                "grounded": grounded,
                "reason": reason,
            }
        )
    total = len(rows)
    ai_resolution = answered / total if total else 0.0
    report = {
        "total": total,
        "accuracy": round(sum(r["correct"] for r in rows) / total, 3) if total else 0.0,
        "hallucination_rate": round(ungrounded / answered, 3) if answered else 0.0,
        "ai_resolution_rate": round(ai_resolution, 3),
        "llm_mode": config.LLM_PROVIDER if llm.is_enabled() else "offline",
        "cost": cost_model(ai_resolution),
        "rows": rows,
    }
    er = EvalRun(org_id=org.id, report=json.dumps(report))
    db.add(er)
    db.commit()
    report["run_at"] = er.created_at.isoformat()
    return report


def latest(db: Session, org: Organization) -> dict | None:
    er = db.scalars(
        select(EvalRun).where(EvalRun.org_id == org.id).order_by(EvalRun.id.desc()).limit(1)
    ).first()
    if not er:
        return None
    report = json.loads(er.report)
    report["run_at"] = er.created_at.isoformat()
    return report
