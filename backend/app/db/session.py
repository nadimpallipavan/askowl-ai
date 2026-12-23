"""Database engine and session. SQLite locally, Postgres in production (DATABASE_URL)."""

from collections.abc import Iterator

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core import config


class Base(DeclarativeBase):
    pass


_engine = None
_SessionLocal: sessionmaker | None = None


def _url() -> str:
    if config.DATABASE_URL:
        return config.DATABASE_URL
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{config.DB_PATH}"


def get_engine():
    global _engine, _SessionLocal
    if _engine is None:
        url = _url()
        kwargs = {"check_same_thread": False} if url.startswith("sqlite") else {}
        _engine = create_engine(url, connect_args=kwargs, pool_pre_ping=True)
        if url.startswith("sqlite"):

            @event.listens_for(_engine, "connect")
            def _fk_on(dbapi_conn, _):  # enforce foreign keys / cascades in SQLite
                dbapi_conn.execute("PRAGMA foreign_keys=ON")

        _SessionLocal = sessionmaker(bind=_engine, expire_on_commit=False)
    return _engine


def reset_engine() -> None:
    """Used by tests to point at a fresh database."""
    global _engine, _SessionLocal
    if _engine is not None:
        _engine.dispose()
    _engine, _SessionLocal = None, None


def SessionLocal() -> Session:  # noqa: N802 (factory reads like a class)
    get_engine()
    return _SessionLocal()


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# Columns added after a table first went live. create_all() only creates missing tables, so
# these are added to existing databases here. Append new columns; never edit old entries.
_ADDED_COLUMNS = [
    ("organizations", "voice_provider", "VARCHAR(16) NOT NULL DEFAULT 'twilio'"),
    ("organizations", "voice_minutes_limit", "INTEGER NOT NULL DEFAULT 0"),
    ("organizations", "voice_max_call_minutes", "INTEGER NOT NULL DEFAULT 10"),
    ("users", "role", "VARCHAR(16) NOT NULL DEFAULT 'owner'"),  # v0.9: everyone before teams was an owner
    ("users", "token_version", "INTEGER NOT NULL DEFAULT 0"),  # v0.10
    ("users", "notify_handoffs", "BOOLEAN NOT NULL DEFAULT TRUE"),  # v0.11
    ("tickets", "assigned_to_id", "INTEGER REFERENCES users(id) ON DELETE SET NULL"),
    ("tickets", "contact_name", "VARCHAR(100) NOT NULL DEFAULT ''"),
    ("tickets", "contact", "VARCHAR(200) NOT NULL DEFAULT ''"),
    ("organizations", "timezone", "VARCHAR(64) NOT NULL DEFAULT 'America/New_York'"),  # v0.13
    ("organizations", "booking_enabled", "BOOLEAN NOT NULL DEFAULT FALSE"),
    ("organizations", "booking_hours", "TEXT NOT NULL DEFAULT ''"),
    ("organizations", "booking_min_notice_hours", "INTEGER NOT NULL DEFAULT 2"),
    ("organizations", "booking_days_ahead", "INTEGER NOT NULL DEFAULT 30"),
    ("organizations", "calendar_token", "VARCHAR(64) NOT NULL DEFAULT ''"),
    ("chunks", "semantic_vec", "TEXT NOT NULL DEFAULT ''"),  # v0.14
    ("documents", "source_url", "VARCHAR(500) NOT NULL DEFAULT ''"),  # v0.16
    ("users", "google_sub", "VARCHAR(64) NOT NULL DEFAULT ''"),  # v0.18
    ("tickets", "chat_id", "INTEGER"),  # v0.19
    ("voice_calls", "outcome", "VARCHAR(20) NOT NULL DEFAULT ''"),  # v0.21
    ("voice_calls", "summary", "TEXT NOT NULL DEFAULT ''"),  # v0.21
    ("organizations", "intake_questions", "TEXT NOT NULL DEFAULT '[]'"),  # v0.22
    ("tickets", "intake", "TEXT NOT NULL DEFAULT '[]'"),  # v0.22
    ("organizations", "languages", "VARCHAR(40) NOT NULL DEFAULT 'en'"),  # v0.23
    ("tickets", "lang", "VARCHAR(5) NOT NULL DEFAULT 'en'"),
    ("tickets", "question_en", "TEXT NOT NULL DEFAULT ''"),
    ("tickets", "answer_en", "TEXT NOT NULL DEFAULT ''"),
    ("chats", "lang", "VARCHAR(5) NOT NULL DEFAULT 'en'"),
    ("voice_calls", "lang", "VARCHAR(5) NOT NULL DEFAULT 'en'"),
    ("appointments", "lang", "VARCHAR(5) NOT NULL DEFAULT 'en'"),
    ("organizations", "spam_mode", "VARCHAR(10) NOT NULL DEFAULT 'screen'"),  # v0.24
    ("organizations", "spam_auto_block", "BOOLEAN NOT NULL DEFAULT TRUE"),
    ("organizations", "spam_end_sales", "BOOLEAN NOT NULL DEFAULT TRUE"),
    ("voice_calls", "spam_reason", "VARCHAR(300) NOT NULL DEFAULT ''"),
    ("organizations", "office_hours_enabled", "BOOLEAN NOT NULL DEFAULT FALSE"),  # v0.25
    ("organizations", "office_hours", "TEXT NOT NULL DEFAULT ''"),
    ("organizations", "office_closed", "TEXT NOT NULL DEFAULT '[]'"),
    ("organizations", "office_message", "TEXT NOT NULL DEFAULT ''"),
    ("organizations", "office_after_hours_number", "VARCHAR(40) NOT NULL DEFAULT ''"),
    ("tickets", "after_hours", "BOOLEAN NOT NULL DEFAULT FALSE"),
    # v0.26: businesses from before plans existed keep "early_access" (everything, no limits)
    ("organizations", "plan", "VARCHAR(20) NOT NULL DEFAULT 'early_access'"),
    ("organizations", "trial_ends_at", "TIMESTAMP WITH TIME ZONE"),
    ("organizations", "billing_interval", "VARCHAR(10) NOT NULL DEFAULT ''"),
    ("organizations", "subscription_status", "VARCHAR(20) NOT NULL DEFAULT ''"),
    ("organizations", "current_period_end", "TIMESTAMP WITH TIME ZONE"),
    ("organizations", "stripe_customer_id", "VARCHAR(64) NOT NULL DEFAULT ''"),
    ("organizations", "stripe_subscription_id", "VARCHAR(64) NOT NULL DEFAULT ''"),
    ("organizations", "telnyx_app_id", "VARCHAR(64) NOT NULL DEFAULT ''"),  # v0.28
    ("phone_numbers", "warned_at", "TIMESTAMP WITH TIME ZONE"),  # v0.30
    ("organizations", "voice_style", "VARCHAR(20) NOT NULL DEFAULT ''"),  # v0.35
    ("organizations", "voice_realtime", "BOOLEAN NOT NULL DEFAULT FALSE"),  # v0.37
    ("voice_calls", "offer_ticket", "INTEGER NOT NULL DEFAULT 0"),  # v0.38
    ("organizations", "widget_seen_at", "TIMESTAMP"),  # v0.41
    ("organizations", "widget_seen_host", "VARCHAR(255) NOT NULL DEFAULT ''"),  # v0.41
    ("organizations", "crm_tags", "VARCHAR(300) NOT NULL DEFAULT ''"),  # v0.42
    ("organizations", "agent_capacity", "INTEGER NOT NULL DEFAULT 3"),  # v0.48
    ("users", "agent_status", "VARCHAR(12) NOT NULL DEFAULT 'available'"),  # v0.48
    ("users", "last_seen_at", "TIMESTAMP"),  # v0.48
    ("users", "last_assigned_at", "TIMESTAMP"),  # v0.48
    ("organizations", "reply_minutes_live", "INTEGER NOT NULL DEFAULT 5"),  # v0.49
    ("organizations", "reply_minutes_later", "INTEGER NOT NULL DEFAULT 60"),  # v0.49
    ("organizations", "late_action", "VARCHAR(8) NOT NULL DEFAULT 'move'"),  # v0.49
    ("tickets", "assigned_at", "TIMESTAMP"),  # v0.49
    ("tickets", "first_reply_at", "TIMESTAMP"),  # v0.49
    ("tickets", "late_at", "TIMESTAMP"),  # v0.49
    ("chats", "late_msg_id", "INTEGER"),  # v0.49
    ("chats", "agent_typing_at", "TIMESTAMP"),  # v0.50
    ("chats", "visitor_typing_at", "TIMESTAMP"),  # v0.50
    ("chats", "rating", "INTEGER"),  # v0.50
    ("chats", "rating_comment", "VARCHAR(500) NOT NULL DEFAULT ''"),  # v0.50
    ("chats", "rated_at", "TIMESTAMP"),  # v0.50
    ("chats", "rated_agent_id", "INTEGER"),  # v0.50
    ("chats", "last_agent_id", "INTEGER"),  # v0.50
    ("chats", "visitor_id", "VARCHAR(40) NOT NULL DEFAULT ''"),  # v0.51
    ("chats", "device", "VARCHAR(80) NOT NULL DEFAULT ''"),  # v0.51
    ("chats", "timezone", "VARCHAR(60) NOT NULL DEFAULT ''"),  # v0.51
    ("chats", "current_page", "VARCHAR(300) NOT NULL DEFAULT ''"),  # v0.51
    ("tickets", "tags", "VARCHAR(200) NOT NULL DEFAULT ''"),  # v0.51
    ("organizations", "daily_summary", "BOOLEAN NOT NULL DEFAULT TRUE"),  # v0.51
    ("organizations", "summary_sent_on", "VARCHAR(10) NOT NULL DEFAULT ''"),  # v0.51
    ("organizations", "booking_reminders", "BOOLEAN NOT NULL DEFAULT TRUE"),  # v0.52
    ("appointments", "reminder_sent_at", "TIMESTAMP"),  # v0.52
    ("users", "notify_calls", "BOOLEAN NOT NULL DEFAULT TRUE"),  # v0.52
    ("organizations", "any_language", "BOOLEAN NOT NULL DEFAULT FALSE"),  # v0.53
    ("organizations", "ai_tone", "VARCHAR(12) NOT NULL DEFAULT 'friendly'"),  # v0.53
    ("chats", "channel", "VARCHAR(12) NOT NULL DEFAULT 'web'"),  # v0.53
    ("chats", "channel_user", "VARCHAR(80) NOT NULL DEFAULT ''"),  # v0.53
    ("chats", "channel_link_id", "INTEGER"),  # v0.53
    ("chats", "pending_action_id", "INTEGER"),  # v0.53
    ("chat_messages", "file_id", "INTEGER"),  # v0.53
    ("organizations", "signup_source", "VARCHAR(80) NOT NULL DEFAULT ''"),  # v0.55
    ("organizations", "trial_emails", "VARCHAR(10) NOT NULL DEFAULT ''"),  # v0.55
    ("organizations", "widget_logo", "TEXT NOT NULL DEFAULT ''"),  # v0.60: the business's chat logo
    ("organizations", "widget_logo_type", "VARCHAR(20) NOT NULL DEFAULT ''"),
    ("organizations", "widget_logo_v", "INTEGER NOT NULL DEFAULT 0"),
    ("organizations", "email_verified", "BOOLEAN NOT NULL DEFAULT TRUE"),  # v0.62 (older: verified)
    ("organizations", "verify_token_hash", "VARCHAR(64) NOT NULL DEFAULT ''"),
    ("organizations", "verify_sent_at", "TIMESTAMP WITH TIME ZONE"),
    ("documents", "removed", "VARCHAR(200) NOT NULL DEFAULT ''"),  # v0.65 private details taken out
    ("documents", "internal", "BOOLEAN NOT NULL DEFAULT FALSE"),  # v0.66 team-only documents
    ("documents", "tips", "TEXT NOT NULL DEFAULT ''"),  # v0.68 how to make it answer better
]


def _add_missing_columns(conn) -> None:
    inspector = inspect(conn)
    tables = set(inspector.get_table_names())
    existing: dict[str, set[str]] = {}
    for table, column, ddl in _ADDED_COLUMNS:
        if table not in tables:
            continue  # create_all() made it with every column already
        if table not in existing:
            existing[table] = {c["name"] for c in inspector.get_columns(table)}
        if column not in existing[table]:
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))
            existing[table].add(column)


_INIT_LOCK_ID = 724113  # any constant; identifies the "create tables" lock in Postgres


def init_db() -> None:
    from app.db import models  # noqa: F401  (register tables)

    engine = get_engine()
    if engine.dialect.name == "postgresql":
        # Several server processes start at once; a transaction-level advisory lock makes
        # them create tables one at a time instead of colliding.
        with engine.begin() as conn:
            conn.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": _INIT_LOCK_ID})
            Base.metadata.create_all(conn)
            _add_missing_columns(conn)
    else:
        with engine.begin() as conn:
            Base.metadata.create_all(conn)
            _add_missing_columns(conn)
