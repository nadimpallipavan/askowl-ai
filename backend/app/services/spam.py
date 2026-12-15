"""Spam call protection.

Every incoming call is checked before the assistant answers:

1. The business's own lists: numbers it allowed are never checked; numbers it blocked are rejected
   before the call is answered (so they use no minutes). A rule ending in * blocks a whole prefix.
2. Signs of a robocall, which trigger a robot check ("to reach us, press 1"):
   - a hidden or anonymous number,
   - a caller ID that failed the carrier's STIR/SHAKEN check (Twilio StirVerstat, Telnyx ShakenStirValidated),
     or was only partly verified (attestation C),
   - the same number calling again and again in a few minutes.
   In strict mode, every number that hasn't called before gets the robot check.
3. During the call, sales and robocall scripts ("your car's extended warranty", "verify your Google
   listing") end the call politely.

Spam calls make no tickets, alerts or push notifications. Numbers that fail twice, or play a sales script,
are blocked automatically (can be turned off), and the team can undo anything from the Calls page.
"""

import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Organization, SpamNumber, VoiceCall

MODES = ("off", "screen", "strict")
BURST_CALLS = 4  # this many calls from one number ...
BURST_MINUTES = 10  # ... within this many minutes → robot check
AUTO_BLOCK_AFTER = 2  # failed robot checks before a number is blocked

_HIDDEN = {"", "anonymous", "restricted", "unknown", "private", "unavailable", "266696687", "+266696687", "86282452253"}

# Scripts from sales calls and robocalls. Specific phrases only, so real customers aren't caught.
_SALES = re.compile(
    r"\b("
    r"(car|vehicle|auto)('s)? (extended )?warranty|extended (car |vehicle |auto )?warranty"
    r"|(verify|update|claim) your google (business |my business )?(listing|profile)"
    r"|google (my business|business listing)"
    r"|this is (a|an) (recorded|automated|important) (message|call)"
    r"|this call is (being )?(recorded|from an automated)"
    r"|press (one|1|nine|9) to (speak|talk|be removed|be connected)|to be removed from (our|the) (list|call list)"
    r"|lower (your )?(interest rate|credit card (rate|debt))|credit card (debt|relief) program"
    r"|final (notice|attempt to reach you)"
    r"|social security (number )?(has been )?(suspended|compromised)"
    r"|your (amazon|apple) (account|order) (has been|was) (suspended|locked|charged)"
    r"|merchant (services|processing)|credit card processing (rates|fees)|(seo|search engine optimization) services"
    r"|you('ve| have) been (pre-?)?(selected|approved)|free (cruise|vacation)|student loan forgiveness"
    r"|(business|merchant) (cash advance|funding)|we('ve| have) been trying to reach you"
    # Spanish
    r"|garant[ií]a extendida|esta es una llamada (grabada|automatizada)|oprima (uno|1|nueve|9) para hablar"
    r")\b",
    re.I,
)


@dataclass
class Decision:
    action: str = "allow"  # allow | block | screen
    reasons: list[str] = field(default_factory=list)

    @property
    def reason(self) -> str:
        return "; ".join(self.reasons)


def _now() -> datetime:
    return datetime.now(UTC)


def normalize(number: str) -> str:
    """'+1 (555) 010-0100' → '+15550100100'. Hidden numbers → ''. A trailing * is kept (prefix rules)."""
    raw = (number or "").strip()
    if raw.lower().replace("+", "") in {h.replace("+", "") for h in _HIDDEN} or re.search(r"[a-z]", raw, re.I):
        return ""
    star = raw.endswith("*")
    digits = re.sub(r"\D", "", raw)
    if not digits:
        return ""
    if not raw.startswith("+") and len(digits) == 10:  # US/Canada number without the 1
        digits = "1" + digits
    elif not raw.startswith("+") and raw.startswith("00"):
        digits = digits[2:]
    return "+" + digits + ("*" if star else "")


def is_hidden(caller: str) -> bool:
    return normalize(caller) == ""


def caller_id_problem(params: dict) -> str:
    """The carrier's STIR/SHAKEN result, when it's a warning sign."""
    verstat = (params.get("StirVerstat") or "").strip()  # Twilio
    if verstat.startswith("TN-Validation-Failed"):
        return "Caller ID failed the carrier's check"
    if verstat.startswith("TN-Validation-Passed-C"):
        return "Caller ID only partly verified"
    validated = (params.get("ShakenStirValidated") or "").strip().lower()  # Telnyx
    if validated in ("false", "0"):
        return "Caller ID failed the carrier's check"
    if (params.get("ShakenStirAttestation") or "").strip().upper() == "C":
        return "Caller ID only partly verified"
    return ""


def is_sales_call(speech: str) -> str:
    """The sales or robocall phrase in what was said, or ''."""
    m = _SALES.search(speech or "")
    return m.group(0) if m else ""


# ---------------------------------------------------------------- the business's lists
def rules(db: Session, org: Organization) -> list[SpamNumber]:
    return list(db.scalars(select(SpamNumber).where(SpamNumber.org_id == org.id).order_by(SpamNumber.id.desc())))


def match(db: Session, org: Organization, number: str) -> SpamNumber | None:
    """The allow or block rule for a number (exact rules win over prefixes; allow wins over block)."""
    n = normalize(number)
    if not n:
        return None
    found = None
    for r in rules(db, org):
        exact = r.number == n
        prefix = r.number.endswith("*") and n.startswith(r.number[:-1])
        if exact or prefix:
            rank = (exact, r.kind == "allow")
            if found is None or rank > found[0]:
                found = (rank, r)
    return found[1] if found else None


class SpamError(ValueError):
    pass


def add(db: Session, org: Organization, number: str, kind: str, note: str = "", auto: bool = False) -> SpamNumber:
    if kind not in ("block", "allow"):
        raise SpamError("Choose block or allow.")
    n = normalize(number)
    if not n or len(re.sub(r"\D", "", n)) < 3:
        raise SpamError("Enter a phone number, like +1 555 010 0100, or a prefix ending in *, like +1900*.")
    row = db.scalar(select(SpamNumber).where(SpamNumber.org_id == org.id, SpamNumber.number == n))
    if row is None:
        row = SpamNumber(org_id=org.id, number=n)
        db.add(row)
    row.kind, row.note, row.auto = kind, (note or "")[:200], auto
    db.commit()
    return row


def remove(db: Session, org: Organization, rule_id: int) -> None:
    row = db.get(SpamNumber, rule_id)
    if not row or row.org_id != org.id:
        raise LookupError
    db.delete(row)
    db.commit()


def rule_dict(r: SpamNumber) -> dict:
    return {
        "id": r.id,
        "number": r.number,
        "kind": r.kind,
        "note": r.note,
        "auto": r.auto,
        "created_at": r.created_at.isoformat(),
    }


# ---------------------------------------------------------------- deciding
def _known(db: Session, org: Organization, number: str) -> bool:
    """Has this number had a real (non-spam) call with this business before?"""
    q = select(VoiceCall.id).where(
        VoiceCall.org_id == org.id,
        VoiceCall.caller == number,
        VoiceCall.status.in_(("completed", "in_progress")),
        VoiceCall.outcome != "spam",
    )
    return db.scalar(q.limit(1)) is not None


def _recent_calls(db: Session, org: Organization, number: str) -> int:
    since = _now() - timedelta(minutes=BURST_MINUTES)
    q = select(func.count(VoiceCall.id)).where(
        VoiceCall.org_id == org.id, VoiceCall.caller == number, VoiceCall.started_at >= since
    )
    return db.scalar(q) or 0


def check(db: Session, org: Organization, caller: str, params: dict | None = None) -> Decision:
    """What to do with a new call, before it's answered."""
    params = params or {}
    number = normalize(caller)
    rule = match(db, org, number) if number else None
    if rule and rule.kind == "allow":
        return Decision("allow", ["On your allowed list"])
    if rule:
        return Decision("block", ["On your block list" + (f" ({rule.note})" if rule.note else "")])
    mode = org.spam_mode if org.spam_mode in MODES else "screen"
    if mode == "off":
        return Decision()
    reasons = []
    if not number:
        reasons.append("Hidden number")
    problem = caller_id_problem(params)
    if problem:
        reasons.append(problem)
    if number and _recent_calls(db, org, caller) >= BURST_CALLS:
        reasons.append(f"Called {BURST_CALLS}+ times in {BURST_MINUTES} minutes")
    if mode == "strict" and number and not reasons and not _known(db, org, caller):
        reasons.append("First call from this number")
    return Decision("screen", reasons) if reasons else Decision()


def failed_checks(db: Session, org: Organization, caller: str) -> int:
    since = _now() - timedelta(days=30)
    q = select(func.count(VoiceCall.id)).where(
        VoiceCall.org_id == org.id,
        VoiceCall.caller == caller,
        VoiceCall.status == "spam",
        VoiceCall.spam_reason.like("Didn't pass the robot check%"),
        VoiceCall.started_at >= since,
    )
    return db.scalar(q) or 0


def maybe_auto_block(db: Session, org: Organization, caller: str, why: str) -> bool:
    """Block a number automatically (if the business allows it). True when it was blocked."""
    number = normalize(caller)
    if not org.spam_auto_block or not number or match(db, org, number):
        return False
    add(db, org, number, "block", why, auto=True)
    return True


def month_stats(db: Session, org: Organization) -> dict:
    now = _now()
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    q = select(func.count(VoiceCall.id)).where(
        VoiceCall.org_id == org.id, VoiceCall.outcome == "spam", VoiceCall.started_at >= start
    )
    return {"blocked_this_month": db.scalar(q) or 0}
