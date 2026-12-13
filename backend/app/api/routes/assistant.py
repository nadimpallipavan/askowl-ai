from fastapi import APIRouter

from app.api.routes.health import info
from app.schemas import AskRequest, AskResponse
from app.services import rag, tickets

router = APIRouter(prefix="/api", tags=["assistant"])


@router.post("/ask", response_model=AskResponse)
def ask(body: AskRequest):
    """Answer a question from the knowledge base and log it as a chat ticket."""
    answer = rag.get_kb().answer(body.question)
    ticket_id = tickets.create_ticket(answer, channel="chat")
    return {**answer.to_dict(), "ticket_id": ticket_id}


@router.post("/reload")
def reload_kb():
    """Re-read the knowledge base after editing the .md files."""
    rag.get_kb().reload()
    return info()
