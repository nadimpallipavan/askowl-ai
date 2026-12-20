"""The Inbox (every role): one list of customers who need a person, with the right next step for each."""

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import Current, admin, current
from app.db.session import get_db
from app.schemas import (
    AgentStatusIn,
    CapacityIn,
    InboxAssignIn,
    InboxCalledIn,
    InboxDoneIn,
    NoteIn,
    ReplyIn,
    ReplyRulesIn,
)
from app.services import inbox, routing, tickets

router = APIRouter(prefix="/api/inbox", tags=["inbox"])


@router.get("")
def list_inbox(
    view: str = Query("needs", pattern=r"^(needs|mine|live|done)$"),
    tag: str = Query("", max_length=24),
    cur: Current = Depends(current),
    db: Session = Depends(get_db),
):
    return inbox.list_for(db, cur.org, cur.user, view, tag)


@router.get("/tags")
def tags_in_use(cur: Current = Depends(current), db: Session = Depends(get_db)):
    return inbox.tags_in_use(db, cur.org)


@router.get("/search")
def search(q: str = Query("", max_length=100), cur: Current = Depends(current), db: Session = Depends(get_db)):
    """Find any conversation, open or done, by what was said, a name, an email or a phone number."""
    return inbox.search(db, cur.org, q)


@router.get("/counts")
def inbox_counts(cur: Current = Depends(current), db: Session = Depends(get_db)):
    return inbox.counts(db, cur.org, cur.user)


@router.get("/team")
def team(cur: Current = Depends(current), db: Session = Depends(get_db)):
    """Who is available, busy, away or offline, how many customers each has, and replies today."""
    o = cur.org
    return {
        "capacity": max(1, o.agent_capacity or 3),
        "rules": {
            "live_minutes": o.reply_minutes_live,
            "later_minutes": o.reply_minutes_later,
            "action": o.late_action,
        },
        "people": routing.team(db, o),
    }


@router.put("/rules")
def reply_rules(body: ReplyRulesIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    """How fast the team must reply, and what AskOwl does when nobody does."""
    o = cur.org
    o.reply_minutes_live, o.reply_minutes_later, o.late_action = body.live_minutes, body.later_minutes, body.action
    db.commit()
    return {"live_minutes": o.reply_minutes_live, "later_minutes": o.reply_minutes_later, "action": o.late_action}


@router.post("/status")
def my_status(body: AgentStatusIn, cur: Current = Depends(current), db: Session = Depends(get_db)):
    """Available: new customers can be given to me. Away: they go to someone else (or wait)."""
    routing.set_status(db, cur.org, cur.user, body.status)
    return {"status": cur.user.agent_status}


@router.put("/capacity")
def capacity(body: CapacityIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    """How many customers one person handles at a time before new ones go to someone else."""
    cur.org.agent_capacity = body.capacity
    db.commit()
    routing.drain(db, cur.org)
    return {"capacity": cur.org.agent_capacity}


def _run(fn, db: Session, cur: Current, ref: str, *args) -> dict:
    try:
        fn(db, cur.org, cur.user, ref, *args)
    except LookupError as e:
        raise HTTPException(404, "Conversation not found.") from e
    except (inbox.InboxError, tickets.TicketError) as e:
        raise HTTPException(400, str(e)) from e
    return inbox.detail(db, cur.org, ref)


@router.get("/{ref}")
def get_conversation(ref: str, cur: Current = Depends(current), db: Session = Depends(get_db)):
    try:
        return inbox.detail(db, cur.org, ref)
    except LookupError as e:
        raise HTTPException(404, "Conversation not found.") from e


@router.post("/{ref}/assign")
def assign(ref: str, body: InboxAssignIn, cur: Current = Depends(current), db: Session = Depends(get_db)):
    return _run(inbox.assign, db, cur, ref, body.user_id)


@router.post("/{ref}/done")
def done(ref: str, body: InboxDoneIn, cur: Current = Depends(current), db: Session = Depends(get_db)):
    return _run(inbox.done, db, cur, ref, body.note, body.notify_customer)


@router.post("/{ref}/reopen")
def reopen(ref: str, cur: Current = Depends(current), db: Session = Depends(get_db)):
    return _run(inbox.reopen, db, cur, ref)


@router.post("/{ref}/email")
def email_reply(ref: str, body: ReplyIn, cur: Current = Depends(current), db: Session = Depends(get_db)):
    return _run(inbox.email_reply, db, cur, ref, body.body, body.close)


@router.post("/{ref}/notes", status_code=201)
def add_note(ref: str, body: NoteIn, cur: Current = Depends(current), db: Session = Depends(get_db)):
    return _run(inbox.note, db, cur, ref, body.body)


class TagsIn(BaseModel):
    tags: list[str] = Field(default_factory=list, max_length=8)


@router.put("/{ref}/tags")
def set_tags(ref: str, body: TagsIn, cur: Current = Depends(current), db: Session = Depends(get_db)):
    return _run(inbox.set_tags, db, cur, ref, body.tags)


@router.post("/{ref}/suggest")
def suggest(ref: str, cur: Current = Depends(current), db: Session = Depends(get_db)):
    """A draft reply from the business's documents, for the team to check and send."""
    try:
        return inbox.suggest(db, cur.org, ref)
    except LookupError as e:
        raise HTTPException(404, "Conversation not found.") from e
    except inbox.InboxError as e:
        raise HTTPException(400, str(e)) from e


@router.post("/{ref}/called")
def called_back(ref: str, body: InboxCalledIn, cur: Current = Depends(current), db: Session = Depends(get_db)):
    return _run(inbox.called_back, db, cur, ref, body.outcome)
