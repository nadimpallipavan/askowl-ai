"""Database engine and session. SQLite locally, Postgres in production (DATABASE_URL)."""

from collections.abc import Iterator

from sqlalchemy import create_engine, event, text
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
    else:
        Base.metadata.create_all(engine)
