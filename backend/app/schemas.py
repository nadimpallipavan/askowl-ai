"""Request/response models (the API contract shared with the frontend)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class SignupRequest(BaseModel):
    business_name: str = Field(..., min_length=2, max_length=200)
    email: str = Field(..., min_length=5, max_length=254, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(..., min_length=8, max_length=200)
    name: str = Field("", max_length=200)
    source: str = Field("", max_length=120)  # where they came from: ?ref= or utm_source on the homepage
    website: str = Field("", max_length=200)  # hidden from people: only bots fill it in
    elapsed_ms: int = Field(0, ge=0, le=86_400_000)  # how long the form was open


class LoginRequest(BaseModel):
    email: str
    password: str


class AskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000, examples=["My TV says no signal"])
    chat_id: int | None = None  # website chat: continue this conversation (its key goes in the X-Chat-Key header)
    page: str = Field("", max_length=300)  # website chat: the page it was opened on
    lang: str | None = Field(None, max_length=5)  # the visitor's chosen language ("en", "es")
    visitor_id: str = Field("", max_length=40)  # website chat: the same browser keeps the same id (returning visitor)
    tz: str = Field("", max_length=60)  # website chat: the visitor's time zone, e.g. America/Chicago
    history: list[tuple[str, str]] = Field(default_factory=list, max_length=12)  # Try it: the conversation so far


class SettingsUpdate(BaseModel):
    name: str | None = Field(None, min_length=2, max_length=200)
    greeting: str | None = Field(None, max_length=500)
    handoff_number: str | None = Field(None, max_length=32, pattern=r"^(\+[1-9]\d{6,14})?$")
    widget_color: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")
    voice_provider: str | None = Field(None, pattern=r"^(twilio|telnyx)$")
    voice_minutes_limit: int | None = Field(None, ge=0, le=1_000_000)
    voice_max_call_minutes: int | None = Field(None, ge=0, le=240)
    voice_style: str | None = Field(
        None, pattern=r"^(us_female|us_male|gb_female|gb_male|in_female|au_female|au_male)$"
    )
    voice_realtime: bool | None = None
    ai_tone: str | None = Field(None, pattern=r"^(friendly|professional|short)$")
    any_language: bool | None = None


class TicketUpdate(BaseModel):
    status: str = Field(..., pattern=r"^(closed|handoff)$")
    note: str = Field("", max_length=2000)
    notify_customer: bool = False  # closing: also email the customer that it's taken care of


class ReplyIn(BaseModel):
    body: str = Field(..., min_length=1, max_length=5000)
    close: bool = False


class EvalCaseIn(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000)
    expected_keywords: list[str] = Field(default_factory=list)
    should_handoff: bool = False


class QuickAnswerIn(BaseModel):
    question: str = Field(..., min_length=3, max_length=500)
    answer: str = Field(..., min_length=2, max_length=5000)


class CloseQuestionIn(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)


class ContractIn(BaseModel):
    vendor: str = Field(..., min_length=2, max_length=200)
    rates: dict[str, float] = Field(..., min_length=1)
    usage: dict[str, float] = Field(default_factory=dict)
    tolerance: float = Field(0.01, ge=0, le=0.5)
    notes: str = Field("", max_length=2000)


class InvoiceCheckIn(BaseModel):
    text: str = Field(..., min_length=1, max_length=200_000)
    contract_id: int | None = None


class AuditStatusIn(BaseModel):
    status: str = Field(..., pattern=r"^(review|approved|disputed|resolved)$")


class ResearchIn(BaseModel):
    question: str = Field(..., min_length=5, max_length=500)
    urls: list[str] = Field(default_factory=list, max_length=5)


_EMAIL = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class InviteIn(BaseModel):
    email: str = Field(..., min_length=5, max_length=254, pattern=_EMAIL)
    role: str = Field("agent", pattern=r"^(owner|admin|agent)$")
    send_email: bool = True


class RoleIn(BaseModel):
    role: str = Field(..., pattern=r"^(owner|admin|agent)$")


class AcceptInviteIn(BaseModel):
    name: str = Field("", max_length=200)
    password: str = Field(..., min_length=8, max_length=200)


class ForgotIn(BaseModel):
    email: str = Field(..., min_length=3, max_length=254)


class ResetIn(BaseModel):
    password: str = Field(..., min_length=8, max_length=200)


class PasswordChangeIn(BaseModel):
    current_password: str = Field("", max_length=200)  # not needed for Google accounts with no password yet
    new_password: str = Field(..., min_length=8, max_length=200)


class ContactIn(BaseModel):
    key: str = Field(..., max_length=64)
    name: str = Field("", max_length=100)
    contact: str = Field(..., min_length=3, max_length=200)
    answers: dict[str, str] = Field(default_factory=dict, max_length=10)  # intake question id -> answer


class AssignIn(BaseModel):
    user_id: int | None = None  # None = unassign


class NoteIn(BaseModel):
    body: str = Field(..., min_length=1, max_length=2000)


class ProfileIn(BaseModel):
    name: str | None = Field(None, max_length=200)
    notify_handoffs: bool | None = None
    notify_calls: bool | None = None


class HoursIn(BaseModel):
    day: int = Field(..., ge=0, le=6)
    start: str = Field(..., pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    end: str = Field(..., pattern=r"^([01]\d|2[0-3]):[0-5]\d$")


class BookingSettingsIn(BaseModel):
    enabled: bool
    timezone: str = Field(..., max_length=64)
    min_notice_hours: int = Field(2, ge=0, le=24 * 14)
    days_ahead: int = Field(30, ge=1, le=365)
    hours: list[HoursIn] = Field(default_factory=list, max_length=50)
    reminders: bool = True  # email customers the day before


class ServiceIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    duration_minutes: int = Field(..., ge=5, le=8 * 60)
    price: str = Field("", max_length=60)
    active: bool = True


class BookIn(BaseModel):
    service_id: int
    start: datetime
    name: str = Field(..., min_length=1, max_length=100)
    contact: str = Field(..., min_length=3, max_length=200)
    note: str = Field("", max_length=1000)
    lang: str = Field("en", max_length=5)  # language of the confirmation email


class StaffBookIn(BookIn):
    outside_hours: bool = False  # staff may book outside opening hours (no overlap allowed)


class WebhookIn(BaseModel):
    url: str = Field(..., min_length=8, max_length=500)
    events: list[str] = Field(..., min_length=1, max_length=10)
    description: str = Field("", max_length=100)


class WebhookUpdate(BaseModel):
    url: str | None = Field(None, min_length=8, max_length=500)
    events: list[str] | None = Field(None, min_length=1, max_length=10)
    description: str | None = Field(None, max_length=100)
    active: bool | None = None


class SiteImportIn(BaseModel):
    url: str = Field(..., min_length=4, max_length=500)
    max_pages: int = Field(25, ge=1, le=200)


class GoogleSignIn(BaseModel):
    credential: str = Field(..., min_length=20, max_length=5000)  # Google's signed ID token
    business_name: str = Field("", max_length=120)  # only when creating a new account
    source: str = Field("", max_length=120)


class GoogleJoin(BaseModel):
    credential: str = Field(..., min_length=20, max_length=5000)


class ChatReplyIn(BaseModel):
    text: str = Field(..., min_length=1, max_length=2000)


class PushKeys(BaseModel):
    p256dh: str = Field(..., min_length=10, max_length=200)
    auth: str = Field(..., min_length=4, max_length=100)


class PushSubscribeIn(BaseModel):
    endpoint: str = Field(..., min_length=10, max_length=1000)
    keys: PushKeys
    label: str = Field("", max_length=120)


class PushUnsubscribeIn(BaseModel):
    endpoint: str = Field("", max_length=1000)
    id: int | None = None


class ApiKeyIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)


class CheckoutIn(BaseModel):
    plan: Literal["starter", "growth", "pro"]
    interval: Literal["month", "year"] = "month"


class ClosedDayIn(BaseModel):
    from_: str = Field(..., alias="from", max_length=10)
    to: str = Field("", max_length=10)
    note: str = Field("", max_length=80)

    model_config = {"populate_by_name": True}

    def model_dump(self, **kw):  # keep the "from" key the rest of the app uses
        return {"from": self.from_, "to": self.to, "note": self.note}


class OfficeHoursIn(BaseModel):
    enabled: bool = False
    timezone: str = Field("America/New_York", max_length=64)
    hours: list[HoursIn] = Field(default_factory=list, max_length=21)
    closed: list[ClosedDayIn] = Field(default_factory=list, max_length=60)
    message: str = Field("", max_length=500)
    after_hours_number: str = Field("", max_length=40)


class SpamSettingsIn(BaseModel):
    mode: Literal["off", "screen", "strict"] = "screen"
    auto_block: bool = True
    end_sales: bool = True


class SpamNumberIn(BaseModel):
    number: str = Field(..., min_length=3, max_length=40)
    kind: Literal["block", "allow"] = "block"
    note: str = Field("", max_length=200)


class LanguagesIn(BaseModel):
    spanish: bool


class IntakeQuestionIn(BaseModel):
    id: str = Field("", max_length=16)
    label: str = Field(..., max_length=200)
    kind: str = Field("text", max_length=10)
    required: bool = False
    channel: str = Field("both", max_length=6)
    options: list[str] = Field(default_factory=list, max_length=10)


class IntakeIn(BaseModel):
    questions: list[IntakeQuestionIn] = Field(default_factory=list, max_length=6)


class InboxAssignIn(BaseModel):
    user_id: int | None = None


class InboxDoneIn(BaseModel):
    note: str = Field("", max_length=2000)
    notify_customer: bool = False


class InboxCalledIn(BaseModel):
    outcome: str = Field("", max_length=500)


class AgentStatusIn(BaseModel):
    status: str = Field(..., pattern=r"^(available|away)$")


class CapacityIn(BaseModel):
    capacity: int = Field(..., ge=1, le=20)


class ReplyRulesIn(BaseModel):
    live_minutes: int = Field(..., ge=1, le=120)  # customer on the website
    later_minutes: int = Field(..., ge=5, le=1440)  # customer left an email or phone number
    action: str = Field(..., pattern=r"^(move|alert)$")


class SavedReplyIn(BaseModel):
    shortcut: str = Field(..., min_length=1, max_length=40)
    title: str = Field("", max_length=80)
    body: str = Field(..., min_length=1, max_length=2000)


class RatingIn(BaseModel):
    rating: int = Field(..., ge=-1, le=1)
    comment: str = Field("", max_length=500)
