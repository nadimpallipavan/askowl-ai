from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import Current, current
from app.db.session import get_db
from app.schemas import AskRequest
from app.services import rag, tickets

router = APIRouter(prefix="/api", tags=["assistant"])


@router.post("/ask")
def ask(body: AskRequest, cur: Current = Depends(current), db: Session = Depends(get_db)):
    """Test the assistant as the business owner (logged as a 'playground' ticket). history: the earlier
    questions and answers of this test conversation, so follow-ups work as they do in the website chat."""
    history = [(r if r in ("customer", "assistant") else "customer", t[:2000]) for r, t in body.history[-8:]]
    answer = rag.answer(db, cur.org, body.question, history=history)
    ticket = tickets.create(db, cur.org, answer, channel="playground")
    return {**answer.to_dict(), "ticket_id": ticket.id}
