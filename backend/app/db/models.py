"""Tables. Every business-owned row carries org_id: that's how one customer never sees another's data."""

from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

from app.db.session import Base


def _now() -> datetime:
    return datetime.now(UTC)


class UTCDateTime(TypeDecorator):
    """Timezone-aware UTC datetimes on every database. SQLite drops the timezone when it stores a
    datetime, so values read back are marked as UTC again (Postgres keeps it already)."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is not None and value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value

    def process_result_value(self, value, dialect):
        if value is not None and value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    slug: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    greeting: Mapped[str | None] = mapped_column(Text, default=None)
    handoff_number: Mapped[str | None] = mapped_column(String(32), default=None)
    widget_color: Mapped[str] = mapped_column(String(16), default="#4f46e5")
    # The business's own logo for the chat header (PNG/JPEG/WebP, base64; small, so it lives in the row)
    widget_logo: Mapped[str] = mapped_column(Text, default="")
    widget_logo_type: Mapped[str] = mapped_column(String(20), default="")
    widget_logo_v: Mapped[int] = mapped_column(Integer, default=0)  # bumps on change, so browsers fetch the new one
    # The owner confirmed their email (the chat goes live on their website only after that)
    email_verified: Mapped[bool] = mapped_column(Boolean, default=True)
    verify_token_hash: Mapped[str] = mapped_column(String(64), default="")
    verify_sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    widget_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)  # chat loaded on their site
    widget_seen_host: Mapped[str] = mapped_column(String(255), default="")  # ...on this website
    crm_tags: Mapped[str] = mapped_column(String(300), default="")  # HQ labels, comma-separated
    agent_capacity: Mapped[int] = mapped_column(Integer, default=3)  # customers one person handles at a time
    reply_minutes_live: Mapped[int] = mapped_column(Integer, default=5)  # reply deadline, customer on the website
    reply_minutes_later: Mapped[int] = mapped_column(Integer, default=60)  # deadline when they left (email, call)
    late_action: Mapped[str] = mapped_column(String(8), default="move")  # move | alert, when the deadline passes
    daily_summary: Mapped[bool] = mapped_column(Boolean, default=True)  # morning email to the owner and admins
    summary_sent_on: Mapped[str] = mapped_column(String(10), default="")  # local date of the last summary
    booking_reminders: Mapped[bool] = mapped_column(Boolean, default=True)  # email customers the day before
    any_language: Mapped[bool] = mapped_column(Boolean, default=False)  # chat: answer in the customer's language
    ai_tone: Mapped[str] = mapped_column(String(12), default="friendly")  # friendly | professional | short
    signup_source: Mapped[str] = mapped_column(String(80), default="")  # where they came from (?ref= / utm)
    trial_emails: Mapped[str] = mapped_column(String(10), default="")  # trial emails sent: s=setup w=3-days e=ended
    kb_version: Mapped[int] = mapped_column(Integer, default=0)  # bumps on every doc change
    # Phone line: which carrier sends the calls, and the limits that keep costs predictable.
    voice_provider: Mapped[str] = mapped_column(String(16), default="twilio")  # twilio | telnyx
    voice_minutes_limit: Mapped[int] = mapped_column(Integer, default=0)  # per calendar month; 0 = no limit
    voice_max_call_minutes: Mapped[int] = mapped_column(Integer, default=10)  # one call; 0 = no limit
    # Online booking (see services/booking.py).
    # Hours are JSON: [{"day": 0-6 (Mon-Sun), "start": "09:00", "end": "17:00"}]
    timezone: Mapped[str] = mapped_column(String(64), default="America/New_York")
    booking_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    booking_hours: Mapped[str] = mapped_column(Text, default="")
    booking_min_notice_hours: Mapped[int] = mapped_column(Integer, default=2)
    booking_days_ahead: Mapped[int] = mapped_column(Integer, default=30)
    calendar_token: Mapped[str] = mapped_column(String(64), default="")  # secret part of the calendar feed link
    # Questions asked before a handoff (JSON list; see services/intake.py)
    intake_questions: Mapped[str] = mapped_column(Text, default="[]")
    # Languages customers are answered in, comma-separated ("en" or "en,es")
    languages: Mapped[str] = mapped_column(String(40), default="en")
    # Spam calls: off | screen (robot check for suspicious callers) | strict (robot check for every new number)
    spam_mode: Mapped[str] = mapped_column(String(10), default="screen")
    spam_auto_block: Mapped[bool] = mapped_column(Boolean, default=True)  # block numbers that keep failing
    spam_end_sales: Mapped[bool] = mapped_column(Boolean, default=True)  # end sales and robocall scripts
    # Office hours: when the team is there (chat and phone behave differently while closed)
    office_hours_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    office_hours: Mapped[str] = mapped_column(Text, default="")  # [{"day", "start", "end"}] like booking hours
    office_closed: Mapped[str] = mapped_column(Text, default="[]")  # [{"from", "to", "note"}] holidays
    office_message: Mapped[str] = mapped_column(Text, default="")  # the business's own "we're closed" text
    office_after_hours_number: Mapped[str] = mapped_column(String(40), default="")  # urgent calls when closed
    # Plan and billing (see services/plans.py and billing.py)
    # trial | starter | growth | pro | early_access (businesses from before plans existed)
    plan: Mapped[str] = mapped_column(String(20), default="early_access")
    trial_ends_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), default=None)
    billing_interval: Mapped[str] = mapped_column(String(10), default="")  # month | year
    subscription_status: Mapped[str] = mapped_column(String(20), default="")  # active | past_due | canceled | ""
    current_period_end: Mapped[datetime | None] = mapped_column(UTCDateTime(), default=None)
    stripe_customer_id: Mapped[str] = mapped_column(String(64), default="")
    telnyx_app_id: Mapped[str] = mapped_column(String(64), default="")  # voice app for AskOwl numbers
    voice_style: Mapped[str] = mapped_column(String(20), default="")  # assistant's phone voice (voices.py)
    voice_realtime: Mapped[bool] = mapped_column(Boolean, default=False)  # real-time calls (relay.py)
    stripe_subscription_id: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)

    users: Mapped[list["User"]] = relationship(back_populates="org", cascade="all, delete-orphan")


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    password_hash: Mapped[str] = mapped_column(String(300))
    role: Mapped[str] = mapped_column(String(16), default="owner")  # owner | admin | agent
    # Bumped when the password changes; logins made before that stop working.
    token_version: Mapped[int] = mapped_column(Integer, default=0)
    notify_handoffs: Mapped[bool] = mapped_column(Boolean, default=True)  # email me when a question needs a person
    notify_calls: Mapped[bool] = mapped_column(Boolean, default=True)  # owners/admins: email me after every call
    google_sub: Mapped[str] = mapped_column(String(64), default="")  # Google account id, once they sign in with Google
    agent_status: Mapped[str] = mapped_column(String(12), default="available")  # available | away (for routing)
    last_seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)  # dashboard open
    last_assigned_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)  # last customer given
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)

    org: Mapped[Organization] = relationship(back_populates="users")

    @property
    def has_password(self) -> bool:
        """False for accounts made with Google that never chose a password."""
        return self.password_hash.startswith("pbkdf2_")


class PasswordReset(Base):
    """A "forgot password" link. Only the SHA-256 of its token is stored; it works once."""

    __tablename__ = "password_resets"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime())


class Invite(Base):
    """A link that lets someone join a business. Only the SHA-256 of the link's token is stored."""

    __tablename__ = "invites"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    email: Mapped[str] = mapped_column(String(254), index=True)
    role: Mapped[str] = mapped_column(String(16))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    invited_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), default=None)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime())


class Document(Base):
    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    filename: Mapped[str] = mapped_column(String(300))
    content_type: Mapped[str] = mapped_column(String(100), default="")
    chars: Mapped[int] = mapped_column(Integer, default=0)
    chunk_count: Mapped[int] = mapped_column(Integer, default=0)
    source_url: Mapped[str] = mapped_column(String(500), default="")  # set for pages imported from a website
    removed: Mapped[str] = mapped_column(String(200), default="")  # private details taken out, e.g. "1 password"
    internal: Mapped[bool] = mapped_column(Boolean, default=False)  # team only: never used in answers to customers
    tips: Mapped[str] = mapped_column(Text, default="")  # how to make it answer better, one per line
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)

    chunks: Mapped[list["Chunk"]] = relationship(back_populates="document", cascade="all, delete-orphan")


class Chunk(Base):
    __tablename__ = "chunks"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    document_id: Mapped[int] = mapped_column(ForeignKey("documents.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    heading: Mapped[str] = mapped_column(String(400), default="")
    text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[str | None] = mapped_column(Text, default=None)  # JSON list of floats
    # Meaning vector from the local model: "<model name>|<base64 float32>" (see services/semantic.py)
    semantic_vec: Mapped[str] = mapped_column(Text, default="")

    document: Mapped[Document] = relationship(back_populates="chunks")


class Ticket(Base):
    __tablename__ = "tickets"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now, index=True)
    channel: Mapped[str] = mapped_column(String(20))  # voice | web | playground
    caller: Mapped[str] = mapped_column(String(100), default="")
    call_id: Mapped[str] = mapped_column(String(100), default="")
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(20), index=True)  # ai_resolved | handoff | closed
    sources: Mapped[str] = mapped_column(Text, default="[]")
    note: Mapped[str] = mapped_column(Text, default="")  # latest closing note (history is in ticket_events)
    assigned_to_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), default=None, index=True
    )
    contact_name: Mapped[str] = mapped_column(String(100), default="")  # left by a website visitor
    contact: Mapped[str] = mapped_column(String(200), default="")  # their email or phone
    chat_id: Mapped[int | None] = mapped_column(Integer, default=None, index=True)  # website chat it came from
    intake: Mapped[str] = mapped_column(Text, default="[]")  # answers to the intake questions: [{"q", "a"}]
    lang: Mapped[str] = mapped_column(String(5), default="en")  # the customer's language
    question_en: Mapped[str] = mapped_column(Text, default="")  # English version for the team (Spanish questions)
    answer_en: Mapped[str] = mapped_column(Text, default="")  # the English answer before translation
    after_hours: Mapped[bool] = mapped_column(Boolean, default=False)  # came in while the business was closed
    assigned_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)  # given to its person
    first_reply_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)  # team first responded
    late_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)  # deadline missed, handled
    tags: Mapped[str] = mapped_column(String(200), default="")  # the team's labels, comma-separated


class Service(Base):
    """Something a customer can book, e.g. "Cleaning, 60 minutes"."""

    __tablename__ = "services"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    duration_minutes: Mapped[int] = mapped_column(Integer, default=30)
    price: Mapped[str] = mapped_column(String(60), default="")  # shown as written, e.g. "$99"
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)


class Appointment(Base):
    __tablename__ = "appointments"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    service_id: Mapped[int | None] = mapped_column(ForeignKey("services.id", ondelete="SET NULL"), default=None)
    service_name: Mapped[str] = mapped_column(String(120))  # kept if the service is later removed
    start_at: Mapped[datetime] = mapped_column(UTCDateTime(), index=True)
    end_at: Mapped[datetime] = mapped_column(UTCDateTime())
    customer_name: Mapped[str] = mapped_column(String(100), default="")
    customer_contact: Mapped[str] = mapped_column(String(200), default="")  # email or phone
    note: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(String(20), default="booked", index=True)  # booked | cancelled
    channel: Mapped[str] = mapped_column(String(20), default="web")  # web | staff
    lang: Mapped[str] = mapped_column(String(5), default="en")  # language of the confirmation email
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), default=None)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)
    reminder_sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)  # the day-before email


class ServerKey(Base):
    """Keys the server makes for itself once and keeps (e.g. the Web Push signing key)."""

    __tablename__ = "server_keys"

    name: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[str] = mapped_column(Text)


class PushSubscription(Base):
    """One phone or browser that gets push notifications for one team member."""

    __tablename__ = "push_subscriptions"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    endpoint: Mapped[str] = mapped_column(String(1000), unique=True)
    p256dh: Mapped[str] = mapped_column(String(200))
    auth: Mapped[str] = mapped_column(String(100))
    label: Mapped[str] = mapped_column(String(120), default="")  # e.g. "iPhone", shown in My account
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)


class Chat(Base):
    """One website-chat conversation. AskOwl answers until someone on the team joins; then AskOwl pauses
    and the person replies, until they hand it back or end it."""

    __tablename__ = "chats"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    key_hash: Mapped[str] = mapped_column(String(64))  # SHA-256 of the visitor's private chat key
    status: Mapped[str] = mapped_column(String(12), default="ai", index=True)  # ai | waiting | human | closed
    agent_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), default=None)
    visitor_name: Mapped[str] = mapped_column(String(100), default="")
    visitor_contact: Mapped[str] = mapped_column(String(200), default="")
    page: Mapped[str] = mapped_column(String(300), default="")  # the page of the business's site it started on
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)
    last_message_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now, index=True)
    visitor_seen_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)  # last time the widget checked in
    lang: Mapped[str] = mapped_column(String(5), default="en")
    late_msg_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # customer message we warned about
    agent_typing_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    visitor_typing_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    rating: Mapped[int | None] = mapped_column(Integer, nullable=True)  # 1 good, -1 bad, after the chat ended
    rating_comment: Mapped[str] = mapped_column(String(500), default="")
    rated_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    rated_agent_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # who the rating is about
    last_agent_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # the last person who was in it
    visitor_id: Mapped[str] = mapped_column(String(40), default="", index=True)  # same browser = same visitor
    device: Mapped[str] = mapped_column(String(80), default="")  # e.g. "iPhone · Safari"
    timezone: Mapped[str] = mapped_column(String(60), default="")  # the visitor's own, e.g. America/Chicago
    current_page: Mapped[str] = mapped_column(String(300), default="")  # the page they're on now
    channel: Mapped[str] = mapped_column(String(12), default="web")  # web | whatsapp | messenger | instagram
    channel_user: Mapped[str] = mapped_column(String(80), default="", index=True)  # their id on that app
    channel_link_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # which connected account
    pending_action_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # lookup waiting for their input


class Contact(Base):
    """The team's own notes about a customer. The customer's history itself is gathered from chats, calls,
    bookings and questions that share their email address or phone number (see services/contacts.py)."""

    __tablename__ = "contacts"
    __table_args__ = (UniqueConstraint("org_id", "key", name="uq_contact_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    key: Mapped[str] = mapped_column(String(220))  # "e:ana@example.com" or "p:5615550142"
    name: Mapped[str] = mapped_column(String(100), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    tags: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)


class SavedReply(Base):
    """A ready answer the team inserts by typing "/" and its shortcut, e.g. /hours."""

    __tablename__ = "saved_replies"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    shortcut: Mapped[str] = mapped_column(String(30))
    title: Mapped[str] = mapped_column(String(80), default="")
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    chat_id: Mapped[int] = mapped_column(ForeignKey("chats.id", ondelete="CASCADE"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    sender: Mapped[str] = mapped_column(String(10))  # visitor | ai | agent | system
    author_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), default=None)
    text: Mapped[str] = mapped_column(Text)
    ticket_id: Mapped[int | None] = mapped_column(Integer, default=None)  # the ticket an AI answer was saved as
    file_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # a photo or PDF sent with it
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)


class ChatFile(Base):
    """A photo or PDF sent in a chat (by the customer or the team). Kept in the database, deleted after
    FILE_KEEP_DAYS. Opened only through a link that carries its random token."""

    __tablename__ = "chat_files"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    chat_id: Mapped[int] = mapped_column(ForeignKey("chats.id", ondelete="CASCADE"), index=True)
    token: Mapped[str] = mapped_column(String(48), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    mime: Mapped[str] = mapped_column(String(40))
    size: Mapped[int] = mapped_column(Integer)
    data: Mapped[bytes] = mapped_column(LargeBinary)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now, index=True)


class ChannelLink(Base):
    """A WhatsApp number, Facebook Page or Instagram account connected to a business. Messages to it come in
    through Meta's webhook and show up in the Inbox like website chats."""

    __tablename__ = "channel_links"
    __table_args__ = (UniqueConstraint("kind", "external_id", name="uq_channel_external"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(12))  # whatsapp | messenger | instagram
    external_id: Mapped[str] = mapped_column(String(64))  # phone number ID, Page ID or Instagram account ID
    label: Mapped[str] = mapped_column(String(100), default="")  # the number or page name, for people
    token_enc: Mapped[str] = mapped_column(Text)  # access token, encrypted with the server's key
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_error: Mapped[str] = mapped_column(String(300), default="")
    last_message_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)


class ChannelEvent(Base):
    """A message id from Meta already handled, so a retried delivery isn't answered twice."""

    __tablename__ = "channel_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    mid: Mapped[str] = mapped_column(String(160), unique=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now, index=True)


class CustomAction(Base):
    """A lookup in the business's own system, e.g. "order status": AskOwl asks the customer for the order
    number, calls the business's address with it, and answers from what comes back."""

    __tablename__ = "custom_actions"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(60))  # "Order status"
    keywords: Mapped[str] = mapped_column(String(300))  # comma-separated words that start it
    input_label: Mapped[str] = mapped_column(String(60))  # "order number"
    input_kind: Mapped[str] = mapped_column(String(12), default="code")  # code | number | email | phone
    url: Mapped[str] = mapped_column(String(500))  # https://… with {input}
    secret: Mapped[str] = mapped_column(String(80))  # signs each request
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    uses: Mapped[int] = mapped_column(Integer, default=0)
    last_status: Mapped[str] = mapped_column(String(200), default="")
    last_used_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)


class AnswerSuggestion(Base):
    """An answer the team gave a customer, offered back to the owner: one click and AskOwl answers that
    question itself next time (see learn.py)."""

    __tablename__ = "answer_suggestions"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    ticket_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    question: Mapped[str] = mapped_column(String(500))
    answer: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(12), default="pending", index=True)  # pending | approved | dismissed
    by_user_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)


class ToolServer(Base):
    """A connected tool server (MCP): the business's own system, like stock, orders or bookings. The owner
    picks which of its tools AskOwl may use; when the documents can't answer, the AI can call them."""

    __tablename__ = "tool_servers"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    url: Mapped[str] = mapped_column(String(500))
    auth_sealed: Mapped[str] = mapped_column(Text, default="")  # Authorization header, encrypted
    tools_json: Mapped[str] = mapped_column(Text, default="[]")  # [{name, description, schema, enabled}]
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    uses: Mapped[int] = mapped_column(Integer, default=0)
    last_status: Mapped[str] = mapped_column(String(200), default="")
    last_used_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)


class SiteImport(Base):
    """One run of "Import from your website" (runs in the background; the page polls it)."""

    __tablename__ = "site_imports"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(String(500))
    max_pages: Mapped[int] = mapped_column(Integer, default=25)
    status: Mapped[str] = mapped_column(String(20), default="running")  # running | done | failed
    pages_checked: Mapped[int] = mapped_column(Integer, default=0)
    pages_added: Mapped[int] = mapped_column(Integer, default=0)
    pages_updated: Mapped[int] = mapped_column(Integer, default=0)
    pages_skipped: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(String(300), default="")
    details: Mapped[str] = mapped_column(Text, default="[]")  # JSON list of {"url", "result", "title"?}
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), default=None)


class ApiKey(Base):
    """A key a business uses to call the AskOwl API from its own systems. Only a hash is stored."""

    __tablename__ = "api_keys"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    prefix: Mapped[str] = mapped_column(String(16))  # shown in the dashboard, e.g. "aok_3fJ9"
    key_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), default=None)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)
    last_used_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), default=None)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), default=None)


class PhoneNumber(Base):
    """A phone number a business got from AskOwl (bought on the server's Telnyx account)."""

    __tablename__ = "phone_numbers"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    number: Mapped[str] = mapped_column(String(20), index=True)  # E.164, e.g. +12125550142
    provider: Mapped[str] = mapped_column(String(16), default="telnyx")
    status: Mapped[str] = mapped_column(String(12), default="pending")  # pending | active | failed | released
    order_id: Mapped[str] = mapped_column(String(64), default="")
    app_id: Mapped[str] = mapped_column(String(64), default="")  # Telnyx TeXML application the calls go to
    locality: Mapped[str] = mapped_column(String(80), default="")  # city
    region: Mapped[str] = mapped_column(String(40), default="")  # state or province
    country: Mapped[str] = mapped_column(String(2), default="US")
    error: Mapped[str] = mapped_column(String(300), default="")
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), default=None)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)
    released_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), default=None)
    warned_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), default=None)  # "will be released" email


class MetricSnapshot(Base):
    """One row per day for AskOwl HQ's trend lines (revenue, businesses), written by the hourly job."""

    __tablename__ = "metric_snapshots"

    day: Mapped[str] = mapped_column(String(10), primary_key=True)  # 2026-12-15
    businesses: Mapped[int] = mapped_column(Integer, default=0)
    paying: Mapped[int] = mapped_column(Integer, default=0)
    trials: Mapped[int] = mapped_column(Integer, default=0)
    mrr: Mapped[float] = mapped_column(Float, default=0.0)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)


class Webhook(Base):
    """An address AskOwl sends events to (Zapier, Make, Slack, Discord, the business's own system)."""

    __tablename__ = "webhooks"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(String(500))
    description: Mapped[str] = mapped_column(String(100), default="")
    events: Mapped[str] = mapped_column(String(300), default="")  # comma-separated event names
    secret: Mapped[str] = mapped_column(String(80))  # signs each request (shown to admins)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    fail_streak: Mapped[int] = mapped_column(Integer, default=0)
    disabled_reason: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)


class WebhookDelivery(Base):
    """Recent sends to a webhook (the last 50 are kept) so the business can see what happened."""

    __tablename__ = "webhook_deliveries"

    id: Mapped[int] = mapped_column(primary_key=True)
    webhook_id: Mapped[int] = mapped_column(ForeignKey("webhooks.id", ondelete="CASCADE"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    delivery_id: Mapped[str] = mapped_column(String(40))
    event: Mapped[str] = mapped_column(String(40))
    ok: Mapped[bool] = mapped_column(Boolean, default=False)
    status_code: Mapped[int] = mapped_column(Integer, default=0)  # 0 = no answer (timeout, refused...)
    error: Mapped[str] = mapped_column(String(300), default="")
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)


class TicketEvent(Base):
    """History of a ticket: notes, assignments, closing and reopening, contact details added."""

    __tablename__ = "ticket_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), default=None)
    author: Mapped[str] = mapped_column(String(200), default="")  # name at the time, kept if the user is removed
    kind: Mapped[str] = mapped_column(String(20))  # note | assigned | closed | reopened | contact
    body: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)


class VoiceCall(Base):
    """One phone call. Duration comes from the carrier's "call ended" webhook."""

    __tablename__ = "voice_calls"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    call_id: Mapped[str] = mapped_column(String(120), index=True)
    provider: Mapped[str] = mapped_column(String(16))
    caller: Mapped[str] = mapped_column(String(100), default="")
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now, index=True)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), default=None)
    duration_seconds: Mapped[int] = mapped_column(Integer, default=0)
    # in_progress | screening (robot check) | completed | blocked (minute limit) | spam
    status: Mapped[str] = mapped_column(String(20), default="in_progress")
    turns: Mapped[int] = mapped_column(Integer, default=0)  # questions the caller asked
    # answered | handed_off | transferred | no_question | blocked; set when the call ends
    outcome: Mapped[str] = mapped_column(String(20), default="")
    summary: Mapped[str] = mapped_column(Text, default="")
    lang: Mapped[str] = mapped_column(String(5), default="en")  # "es" after the caller pressed 2
    offer_ticket: Mapped[int] = mapped_column(Integer, default=0)  # "pass you to our team?" asked for this ticket
    spam_reason: Mapped[str] = mapped_column(String(300), default="")  # why it was screened or blocked


class SpamNumber(Base):
    """A number (or a prefix ending in *) the business blocked or always allows."""

    __tablename__ = "spam_numbers"
    __table_args__ = (UniqueConstraint("org_id", "number", name="uq_spam_number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    number: Mapped[str] = mapped_column(String(40))
    kind: Mapped[str] = mapped_column(String(10), default="block")  # block | allow
    note: Mapped[str] = mapped_column(String(200), default="")
    auto: Mapped[bool] = mapped_column(Boolean, default=False)  # added automatically
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)


class CallTurn(Base):
    """One line of a phone call's transcript: what the assistant said, what the caller said, or what happened."""

    __tablename__ = "call_turns"

    id: Mapped[int] = mapped_column(primary_key=True)
    call_pk: Mapped[int] = mapped_column(ForeignKey("voice_calls.id", ondelete="CASCADE"), index=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    speaker: Mapped[str] = mapped_column(String(10))  # assistant | caller | event
    text: Mapped[str] = mapped_column(Text)
    ticket_id: Mapped[int | None] = mapped_column(Integer, default=None)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)


class EvalCase(Base):
    __tablename__ = "eval_cases"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    question: Mapped[str] = mapped_column(Text)
    expected_keywords: Mapped[str] = mapped_column(Text, default="[]")  # JSON list
    should_handoff: Mapped[bool] = mapped_column(Boolean, default=False)


class EvalRun(Base):
    __tablename__ = "eval_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)
    report: Mapped[str] = mapped_column(Text)  # JSON


class Contract(Base):
    """A vendor contract: agreed unit prices, optionally our own measured usage per item."""

    __tablename__ = "contracts"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    vendor: Mapped[str] = mapped_column(String(200))
    rates: Mapped[str] = mapped_column(Text, default="{}")  # JSON {item: unit price}
    usage: Mapped[str] = mapped_column(Text, default="{}")  # JSON {item: quantity we actually used}
    tolerance: Mapped[float] = mapped_column(Float, default=0.01)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)


class InvoiceAudit(Base):
    __tablename__ = "invoice_audits"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    contract_id: Mapped[int | None] = mapped_column(ForeignKey("contracts.id", ondelete="SET NULL"), default=None)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now, index=True)
    filename: Mapped[str] = mapped_column(String(300), default="")
    vendor: Mapped[str] = mapped_column(String(200), default="")
    invoice_number: Mapped[str] = mapped_column(String(100), default="")
    billed_total: Mapped[float] = mapped_column(Float, default=0.0)
    potential_savings: Mapped[float] = mapped_column(Float, default=0.0)
    status: Mapped[str] = mapped_column(String(20), default="review")  # review | approved | disputed | resolved
    result: Mapped[str] = mapped_column(Text, default="{}")  # full audit JSON


class ResearchReport(Base):
    __tablename__ = "research_reports"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now, index=True)
    question: Mapped[str] = mapped_column(Text)
    mode: Mapped[str] = mapped_column(String(20))  # links-offline | links-ai | web-ai
    markdown: Mapped[str] = mapped_column(Text)
    sources: Mapped[str] = mapped_column(Text, default="[]")  # JSON
    saved_document_id: Mapped[int | None] = mapped_column(Integer, default=None)


class AiUsage(Base):
    """AI (Claude) use per business per month: what it cost AskOwl, and the fair-use cap (plans.ai_limit)."""

    __tablename__ = "ai_usage"
    __table_args__ = (UniqueConstraint("org_id", "month", name="uq_ai_usage_month"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    month: Mapped[str] = mapped_column(String(7))  # "2026-12" (UTC)
    calls: Mapped[int] = mapped_column(Integer, default=0)  # AI replies written (each call to Claude)
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now)


class CrmNote(Base):
    """AskOwl HQ's CRM: a note, a follow-up (task with a due date) or an event (an HQ action) about a
    business, or about a lead from AskOwl's own website chat (lead_ticket_id)."""

    __tablename__ = "crm_notes"

    id: Mapped[int] = mapped_column(primary_key=True)
    org_id: Mapped[int | None] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    lead_ticket_id: Mapped[int | None] = mapped_column(Integer, index=True, nullable=True)
    kind: Mapped[str] = mapped_column(String(10), default="note")  # note | task | event
    body: Mapped[str] = mapped_column(Text, default="")
    author: Mapped[str] = mapped_column(String(254), default="")  # email of the HQ admin
    due_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    done_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), default=_now, index=True)
