"""Support tickets in SQLite. Every question - phone or chat - becomes a ticket,
which is also the data source for the 'solved by AI' metric."""

import json
import sqlite3
from datetime import datetime, timezone

from app.core import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS tickets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    tenant TEXT NOT NULL,
    channel TEXT NOT NULL,          -- voice | chat
    caller TEXT,
    call_id TEXT,
    question TEXT NOT NULL,
    answer TEXT NOT NULL,
    confidence REAL NOT NULL,
    status TEXT NOT NULL,           -- ai_resolved | handoff
    sources TEXT
);
"""


def _conn() -> sqlite3.Connection:
    config.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute(SCHEMA)
    return conn


def create_ticket(answer, channel: str, caller: str = "", call_id: str = "", tenant: str = "") -> int:
    with _conn() as conn:
        cur = conn.execute(
            "INSERT INTO tickets (created_at, tenant, channel, caller, call_id, question, answer,"
            " confidence, status, sources) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
                tenant or config.TENANT,
                channel,
                caller,
                call_id,
                answer.question,
                answer.answer,
                answer.confidence,
                "handoff" if answer.handoff else "ai_resolved",
                json.dumps(answer.sources),
            ),
        )
        return cur.lastrowid


def list_tickets(limit: int = 50) -> list[dict]:
    with _conn() as conn:
        rows = conn.execute("SELECT * FROM tickets ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["sources"] = json.loads(d["sources"] or "[]")
        out.append(d)
    return out


def stats() -> dict:
    with _conn() as conn:
        total = conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]
        resolved = conn.execute("SELECT COUNT(*) FROM tickets WHERE status='ai_resolved'").fetchone()[0]
    return {
        "total": total,
        "ai_resolved": resolved,
        "handoff": total - resolved,
        "ai_resolution_rate": round(resolved / total, 3) if total else 0.0,
    }
