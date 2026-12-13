"""Evaluation engine: the 'report card' that proves the AI is safe to put in front of customers.

Metrics
- accuracy:            share of test questions answered correctly (or correctly handed off)
- hallucination_rate:  share of AI answers containing words not supported by the retrieved documents
- ai_resolution_rate:  share of questions the AI answered without a human
- cost per call:       AI vs human, using the cost model in config.py
"""

import json
import re
from datetime import datetime, timezone

from app.core import config
from app.services import rag

_STOP = set(
    "the a an and or of to in on for is are be with your you our we it this that at by from as "
    "if can will has have not no yes do does please it's i'm i'll so then than also into out up "
    "about there their them they its was were been being which what when where who how".split()
)


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9$.%]+", text.lower()) if w not in _STOP and len(w) > 2]


def grounding_score(answer: str, context: str) -> float:
    """Share of the answer's content words that appear in the retrieved context (1.0 = fully grounded)."""
    words = _words(answer)
    if not words:
        return 1.0
    ctx = set(_words(context))
    return sum(1 for w in words if w.strip(".") in ctx or w in ctx) / len(words)


def cost_model(ai_resolution_rate: float) -> dict:
    ai_call = config.AI_COST_PER_MINUTE * config.AVG_CALL_MINUTES
    human_call = config.HUMAN_HOURLY_COST / config.HUMAN_CALLS_PER_HOUR
    # Calls the AI can't solve still cost the AI minutes plus a human.
    blended = ai_resolution_rate * ai_call + (1 - ai_resolution_rate) * (ai_call + human_call)
    return {
        "ai_cost_per_call": round(ai_call, 2),
        "human_cost_per_call": round(human_call, 2),
        "blended_cost_per_call": round(blended, 2),
        "savings_per_call": round(human_call - blended, 2),
        "savings_pct": round((human_call - blended) / human_call, 3) if human_call else 0.0,
    }


def _results_path(tenant: str):
    return config.DATA_DIR / f"eval_results_{tenant}.json"


def run(tenant: str | None = None) -> dict:
    tenant = tenant or config.TENANT
    kb = rag.get_kb(tenant)
    tests = json.loads((config.tenant_dir(tenant) / "eval" / "testset.json").read_text())

    rows, answered, ungrounded = [], 0, 0
    for t in tests:
        a = kb.answer(t["question"])
        if t.get("should_handoff"):
            correct = a.handoff
            reason = "correctly handed off" if correct else "should have handed off"
        else:
            missing = [k for k in t.get("expected_keywords", []) if k.lower() not in a.answer.lower()]
            correct = not a.handoff and not missing
            reason = "ok" if correct else ("handed off" if a.handoff else f"missing: {', '.join(missing)}")

        grounded = None
        if not a.handoff:
            answered += 1
            score = grounding_score(a.answer, a.context)
            grounded = score >= 0.8
            if not grounded:
                ungrounded += 1
        rows.append(
            {
                "question": t["question"],
                "answer": a.answer,
                "expected_handoff": bool(t.get("should_handoff")),
                "handoff": a.handoff,
                "confidence": round(a.confidence, 3),
                "correct": correct,
                "grounded": grounded,
                "reason": reason,
            }
        )

    total = len(rows)
    ai_resolution = answered / total if total else 0.0
    result = {
        "tenant": tenant,
        "run_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "llm_mode": config.LLM_PROVIDER,
        "total": total,
        "accuracy": round(sum(r["correct"] for r in rows) / total, 3) if total else 0.0,
        "hallucination_rate": round(ungrounded / answered, 3) if answered else 0.0,
        "ai_resolution_rate": round(ai_resolution, 3),
        "cost": cost_model(ai_resolution),
        "rows": rows,
    }
    _results_path(tenant).write_text(json.dumps(result, indent=2))
    return result


def latest(tenant: str | None = None) -> dict | None:
    path = _results_path(tenant or config.TENANT)
    return json.loads(path.read_text()) if path.exists() else None
