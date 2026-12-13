"""Request/response models (the API contract shared with the frontend)."""

from pydantic import BaseModel, Field


class AskRequest(BaseModel):
    question: str = Field(..., min_length=1, examples=["My TV says no signal"])


class Source(BaseModel):
    source: str
    section: str
    score: float


class AskResponse(BaseModel):
    question: str
    answer: str
    confidence: float
    handoff: bool
    sources: list[Source]
    ticket_id: int


class InvoiceRequest(BaseModel):
    text: str = Field(..., min_length=1)
