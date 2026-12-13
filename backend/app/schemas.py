"""Request/response models (the API contract shared with the frontend)."""

from pydantic import BaseModel, Field


class SignupRequest(BaseModel):
    business_name: str = Field(..., min_length=2, max_length=200)
    email: str = Field(..., min_length=5, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(..., min_length=8, max_length=200)
    name: str = Field("", max_length=200)


class LoginRequest(BaseModel):
    email: str
    password: str


class AskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000, examples=["My TV says no signal"])


class SettingsUpdate(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=200)
    greeting: str | None = Field(None, max_length=500)
    handoff_number: str | None = Field(None, max_length=32, pattern=r"^(\+[1-9]\d{6,14})?$")
    widget_color: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")


class TicketUpdate(BaseModel):
    status: str = Field(..., pattern=r"^(closed|handoff)$")
    note: str = Field("", max_length=2000)


class EvalCaseIn(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000)
    expected_keywords: list[str] = Field(default_factory=list)
    should_handoff: bool = False


class InvoiceRequest(BaseModel):
    text: str = Field(..., min_length=1)


class QuickAnswerIn(BaseModel):
    question: str = Field(..., min_length=3, max_length=500)
    answer: str = Field(..., min_length=2, max_length=5000)


class CloseQuestionIn(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
