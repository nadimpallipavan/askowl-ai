"""Spam calls: settings, the block and allow lists, and blocking (or un-blocking) a caller from the Calls page."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import Current, admin, current
from app.db.session import get_db
from app.schemas import SpamNumberIn, SpamSettingsIn
from app.services import calls, spam

router = APIRouter(prefix="/api/spam", tags=["spam calls"])


def _state(db: Session, org) -> dict:
    return {
        "mode": org.spam_mode if org.spam_mode in spam.MODES else "screen",
        "auto_block": org.spam_auto_block,
        "end_sales": org.spam_end_sales,
        "numbers": [spam.rule_dict(r) for r in spam.rules(db, org)],
        **spam.month_stats(db, org),
    }


@router.get("")
def get_spam(cur: Current = Depends(current), db: Session = Depends(get_db)):
    return _state(db, cur.org)


@router.put("/settings")
def save_settings(body: SpamSettingsIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    cur.org.spam_mode, cur.org.spam_auto_block, cur.org.spam_end_sales = body.mode, body.auto_block, body.end_sales
    db.commit()
    return _state(db, cur.org)


@router.post("/numbers", status_code=201)
def add_number(body: SpamNumberIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    try:
        return spam.rule_dict(spam.add(db, cur.org, body.number, body.kind, body.note))
    except spam.SpamError as e:
        raise HTTPException(400, str(e)) from e


@router.delete("/numbers/{rule_id}", status_code=204)
def remove_number(rule_id: int, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    try:
        spam.remove(db, cur.org, rule_id)
    except LookupError as e:
        raise HTTPException(404, "Not found.") from e


@router.post("/calls/{call_pk}/block")
def block_caller(call_pk: int, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    """Block the number a call came from."""
    try:
        call = calls.get(db, cur.org, call_pk)
        rule = spam.add(db, cur.org, call.caller, "block", f"Blocked from a call by {cur.user.name or cur.user.email}")
    except LookupError as e:
        raise HTTPException(404, "Call not found.") from e
    except spam.SpamError as e:
        raise HTTPException(400, "This call has no number to block (the caller hid it).") from e
    return spam.rule_dict(rule)


@router.post("/calls/{call_pk}/not-spam")
def not_spam(call_pk: int, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    """A real customer was caught: always let this number through, and mark the call as not spam."""
    try:
        call = calls.get(db, cur.org, call_pk)
        rule = spam.add(db, cur.org, call.caller, "allow", f"Marked not spam by {cur.user.name or cur.user.email}")
    except LookupError as e:
        raise HTTPException(404, "Call not found.") from e
    except spam.SpamError as e:
        raise HTTPException(400, "This call has no number (the caller hid it), so it can't be allowed.") from e
    if call.outcome == "spam":
        call.outcome, call.spam_reason = "no_question", f"Marked not spam (was: {call.spam_reason})"[:300]
        call.summary = "The call was ended as spam, then marked as not spam by the team."
        db.commit()
    return spam.rule_dict(rule)
