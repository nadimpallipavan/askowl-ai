"""AskOwl learns from the team: when someone answers a question AskOwl passed on, that answer is offered
back to the owner. One click ("Teach AskOwl") saves it as a quick answer, and from then on AskOwl answers
that question itself, for every customer.

Nothing is learned without the owner's click, because a reply to one customer can be personal ("your
order ships tomorrow") and must never be repeated to everyone by mistake. Replies that are only a hello
or a "one moment" aren't offered, and neither are questions that were only asks for a person or complaints.
"""

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import AnswerSuggestion, Organization, Ticket, User

MIN_CHARS = 15
_FILLER = re.compile(
    r"^\s*(hi|hello|hey|thanks?( you)?|you're welcome|ok(ay)?|sure|one (moment|sec(ond)?)|let me (check|see|look)|"
    r"i'?ll (check|look|get back)|checking|got it|no problem|bye|have a (great|good|nice) day)\b[\s!.,]*$",
    re.I,
)


def worth_learning(question: str, answer: str) -> bool:
    from app.services import rag

    a = (answer or "").strip()
    if len(a) < MIN_CHARS or _FILLER.match(a):
        return False
    q = (question or "").strip()
    return bool(q) and not rag.wants_human(q) and not rag.complaint(q)


def offer(db: Session, ticket: Ticket, answer: str, by: User | None) -> AnswerSuggestion | None:
    """The team answered this ticket's question: keep the answer as a suggestion (the most complete reply
    per ticket wins). Never raises: learning must not break replying."""
    try:
        if ticket.channel == "playground" or not worth_learning(ticket.question_en or ticket.question, answer):
            return None
        s = db.scalar(select(AnswerSuggestion).where(AnswerSuggestion.ticket_id == ticket.id))
        if s is None:
            s = AnswerSuggestion(org_id=ticket.org_id, ticket_id=ticket.id,
                                 question=(ticket.question_en or ticket.question)[:500], answer=answer.strip()[:3000],
                                 by_user_id=by.id if by else None)  # fmt: skip
            db.add(s)
        elif s.status == "pending" and len(answer.strip()) > len(s.answer):
            s.answer, s.by_user_id = answer.strip()[:3000], by.id if by else s.by_user_id
        db.commit()
        return s
    except Exception:  # noqa: BLE001
        db.rollback()
        return None


def pending(db: Session, org: Organization) -> list[AnswerSuggestion]:
    q = select(AnswerSuggestion).where(AnswerSuggestion.org_id == org.id, AnswerSuggestion.status == "pending")
    return list(db.scalars(q.order_by(AnswerSuggestion.id.desc()).limit(50)))


def to_dict(db: Session, s: AnswerSuggestion) -> dict:
    who = db.get(User, s.by_user_id) if s.by_user_id else None
    by = (who.name or who.email.split("@")[0]) if who else ""
    return {"id": s.id, "question": s.question, "answer": s.answer, "ticket_id": s.ticket_id, "by": by,
            "created_at": s.created_at.isoformat()}  # fmt: skip


def approve(db: Session, org: Organization, s: AnswerSuggestion, actor: User, question: str = "", answer: str = ""):
    from app.services import documents

    doc, closed = documents.add_quick_answer(db, org, question.strip() or s.question, answer.strip() or s.answer,
                                             actor=actor)  # fmt: skip
    s.status = "approved"
    db.commit()
    return doc, closed


def dismiss(db: Session, s: AnswerSuggestion) -> None:
    s.status = "dismissed"
    db.commit()


def settle_same_question(db: Session, org: Organization, question: str) -> None:
    """A quick answer was saved some other way (Insights, the Teach box): the matching suggestions are done."""
    from app.services.analytics import _key

    key = _key(question)
    for s in pending(db, org):
        if _key(s.question) == key:
            s.status = "approved"
