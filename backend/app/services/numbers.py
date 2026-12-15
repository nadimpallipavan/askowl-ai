"""Phone numbers from AskOwl: a business picks a local number in the dashboard and it starts answering.

How it works (Telnyx's Numbers API, on the server owner's Telnyx account, TELNYX_API_KEY):
1. Search: local numbers by area code, or by city and state/province (US and Canada by default).
2. Get: AskOwl makes the business its own TeXML voice app the first time (calls go to
   /voice/{slug}/incoming, call ends to /voice/{slug}/status, carrier caller checks on for spam
   protection), then orders the number straight onto that app. Nothing to copy or paste.
3. Release: the number goes back to Telnyx and stops ringing. When a business has no numbers left,
   its voice app is deleted too.

When a business stops paying (its assistant is paused), its numbers are released after
PHONE_RELEASE_AFTER_DAYS (30) days, with an email to its owners and admins PHONE_RELEASE_WARN_DAYS (7) days
before. sweep() does this; it runs every hour in the background (main.py) and is safe with several workers:
each number is claimed in the database before it's touched.

Each plan includes a number of phone numbers (plans.py). Owner-side guards keep the phone bill safe:
numbers costing more than PHONE_MAX_MONTHLY_COST / PHONE_MAX_UPFRONT_COST are never offered, each business
may place PHONE_ORDERS_PER_DAY orders a day, and the server holds at most PHONE_SERVER_MAX numbers.
"""

import logging
import re
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core import config
from app.db.models import Organization, PhoneNumber, User
from app.services import email, plans

log = logging.getLogger(__name__)
LIVE = ("pending", "active")  # statuses that count towards a plan's numbers
E164 = re.compile(r"^\+1[2-9]\d{2}[2-9]\d{6}$")  # North American numbers (US and Canada)
COUNTRY_NAMES = {"US": "United States", "CA": "Canada"}


class NumberError(Exception):
    """Safe to show to the user."""


def enabled() -> bool:
    return bool(config.TELNYX_API_KEY)


def _now() -> datetime:
    return datetime.now(UTC)


# ---------------------------------------------------------------- Telnyx API
def telnyx(method: str, path: str, json: dict | None = None, params: dict | None = None) -> dict:
    """One call to Telnyx's API. Raises NumberError with a plain message when it fails."""
    if not enabled():
        raise NumberError("Phone numbers aren't set up on this server yet.")
    try:
        r = httpx.request(
            method,
            f"{config.TELNYX_API.rstrip('/')}/{path}",
            json=json,
            params=params,
            headers={"Authorization": f"Bearer {config.TELNYX_API_KEY}", "Accept": "application/json"},
            timeout=25,
        )
    except httpx.HTTPError as e:
        log.warning("telnyx %s %s: %s", method, path, e)
        raise NumberError("Couldn't reach the phone company. Please try again.") from e
    try:
        body = r.json() if r.content else {}
    except ValueError:
        body = {}
    if r.status_code >= 400:
        errors = body.get("errors") or [{}]
        msg = errors[0].get("detail") or errors[0].get("title") or ""
        log.warning("telnyx %s %s -> %s %s", method, path, r.status_code, msg)
        raise NumberError("The phone company said: " + (msg or f"error {r.status_code}."))
    return body


# ---------------------------------------------------------------- helpers
def pretty(number: str) -> str:
    """+12125550142 -> (212) 555-0142"""
    d = re.sub(r"\D", "", number or "")
    if len(d) == 11 and d.startswith("1"):
        return f"({d[1:4]}) {d[4:7]}-{d[7:]}"
    return number or ""


def _region(item: dict) -> tuple[str, str]:
    city = state = ""
    for r in item.get("region_information") or []:
        if r.get("region_type") == "rate_center" and not city:
            city = r.get("region_name", "")
        if r.get("region_type") == "location":
            city = r.get("region_name", "") or city
        if r.get("region_type") == "state":
            state = r.get("region_name", "")
    return city.title() if city.isupper() else city, state


def _cost(item: dict, key: str) -> float:
    try:
        return float((item.get("cost_information") or {}).get(key) or 0)
    except (TypeError, ValueError):
        return 0.0


def _has_voice(item: dict) -> bool:
    feats = item.get("features")
    if not feats:
        return True  # not listed: assume a normal local number
    return any((f.get("name") if isinstance(f, dict) else f) == "voice" for f in feats)


def live(db: Session, org: Organization) -> list[PhoneNumber]:
    return list(
        db.scalars(
            select(PhoneNumber)
            .where(PhoneNumber.org_id == org.id, PhoneNumber.status.in_(LIVE))
            .order_by(PhoneNumber.id)
        )
    )


def allowed(org: Organization) -> int:
    return plans.limits(org).get("numbers", 1) or 0


def to_dict(n: PhoneNumber) -> dict:
    return {
        "id": n.id,
        "number": n.number,
        "display": pretty(n.number),
        "status": n.status,
        "city": n.locality,
        "region": n.region,
        "country": n.country,
        "error": n.error,
        "created_at": n.created_at.isoformat() if n.created_at else None,
    }


# ---------------------------------------------------------------- search
def search(area_code: str = "", city: str = "", region: str = "", country: str = "US", limit: int = 12) -> list[dict]:
    """Local numbers that can be bought right now, cheapest-safe ones only."""
    country = (country or "US").upper()
    if country not in config.PHONE_COUNTRIES:
        names = ", ".join(COUNTRY_NAMES.get(c, c) for c in config.PHONE_COUNTRIES)
        raise NumberError("Numbers are available in: " + names)
    area_code = re.sub(r"\D", "", area_code or "")
    city, region = (city or "").strip()[:60], (region or "").strip()[:30]
    if area_code and not re.fullmatch(r"[2-9]\d{2}", area_code):
        raise NumberError("An area code is 3 digits, like 212.")
    if not area_code and not city:
        raise NumberError("Type an area code, or a city.")
    params = {
        "filter[country_code]": country,
        "filter[phone_number_type]": "local",
        "filter[limit]": min(max(limit, 1), 20) * 2,  # some are filtered out below
    }
    if area_code:
        params["filter[national_destination_code]"] = area_code
    if city:
        params["filter[locality]"] = city
    if region:
        params["filter[administrative_area]"] = region.upper() if len(region) == 2 else region
    found = []
    for item in telnyx("GET", "available_phone_numbers", params=params).get("data") or []:
        number = item.get("phone_number", "")
        if not E164.match(number) or not _has_voice(item):
            continue
        if _cost(item, "monthly_cost") > config.PHONE_MAX_MONTHLY_COST:
            continue
        if _cost(item, "upfront_cost") > config.PHONE_MAX_UPFRONT_COST:
            continue
        c, r = _region(item)
        found.append({"number": number, "display": pretty(number), "city": c, "region": r, "country": country})
        if len(found) >= limit:
            break
    return found


# ---------------------------------------------------------------- get a number
def _voice_app(db: Session, org: Organization) -> str:
    """This business's Telnyx voice app, made the first time it's needed."""
    if org.telnyx_app_id:
        return org.telnyx_app_id
    base = config.PUBLIC_BASE_URL.rstrip("/")
    body = telnyx(
        "POST",
        "texml_applications",
        json={
            "friendly_name": f"AskOwl {org.slug}"[:60],
            "voice_url": f"{base}/voice/{org.slug}/incoming",
            "voice_method": "post",
            "status_callback": f"{base}/voice/{org.slug}/status",
            "status_callback_method": "post",
            "active": True,
            "inbound": {"shaken_stir_enabled": True},  # carrier caller checks, used by spam protection
            "tags": ["askowl", f"org-{org.id}"],
        },
    )
    org.telnyx_app_id = str((body.get("data") or {}).get("id") or "")
    if not org.telnyx_app_id:
        raise NumberError("The phone company didn't create the voice app. Please try again.")
    db.commit()
    return org.telnyx_app_id


def _check_can_buy(db: Session, org: Organization) -> None:
    have, limit = len(live(db, org)), allowed(org)
    if have >= limit:
        word = "number" if limit == 1 else "numbers"
        more = " Pro includes up to 3." if limit < 3 else ""
        raise NumberError(f"Your plan includes {limit} phone {word}, and you have {have}.{more}")
    since = _now() - timedelta(days=1)
    today = db.scalar(
        select(func.count(PhoneNumber.id)).where(PhoneNumber.org_id == org.id, PhoneNumber.created_at > since)
    )
    if (today or 0) >= config.PHONE_ORDERS_PER_DAY:
        raise NumberError("You've ordered several numbers today. Please try again tomorrow.")
    total = db.scalar(select(func.count(PhoneNumber.id)).where(PhoneNumber.status.in_(LIVE)))
    if (total or 0) >= config.PHONE_SERVER_MAX:
        log.warning("PHONE_SERVER_MAX (%s) reached", config.PHONE_SERVER_MAX)
        raise NumberError("New numbers are paused right now. Please contact support.")


def buy(  # noqa: PLR0913
    db: Session,
    org: Organization,
    user: User | None,
    number: str,
    city: str = "",
    region: str = "",
    country: str = "US",
) -> PhoneNumber:
    number = (number or "").strip()
    if not E164.match(number):
        raise NumberError("Pick a number from the search results.")
    if not plans.answering(org):
        raise NumberError("Choose a plan in Billing first: your assistant is paused.")
    _check_can_buy(db, org)
    app_id = _voice_app(db, org)
    body = telnyx(
        "POST",
        "number_orders",
        json={
            "phone_numbers": [{"phone_number": number}],
            "connection_id": app_id,
            "customer_reference": f"askowl-org-{org.id}",
        },
    )
    order = body.get("data") or {}
    status = _order_status(order, number)
    row = PhoneNumber(
        org_id=org.id,
        number=number,
        order_id=str(order.get("id") or ""),
        app_id=app_id,
        locality=city[:80],
        region=region[:40],
        country=(country or "US").upper()[:2],
        status=status,
        error="The phone company couldn't give us this number. Pick another one." if status == "failed" else "",
        created_by_id=user.id if user else None,
    )
    db.add(row)
    if status in LIVE:
        org.voice_provider = "telnyx"  # calls on this number come from Telnyx
    db.commit()
    log.info("org %s ordered %s: %s", org.id, number, status)
    if status == "failed":
        raise NumberError(row.error)
    return row


def _order_status(order: dict, number: str) -> str:
    """pending | active | failed, from a Telnyx number order."""
    for pn in order.get("phone_numbers") or []:
        if pn.get("phone_number") == number and pn.get("status") in ("failed", "failure"):
            return "failed"
    s = (order.get("status") or "").lower()
    return {"success": "active", "failure": "failed", "failed": "failed"}.get(s, "pending")


def refresh(db: Session, org: Organization) -> list[PhoneNumber]:
    """Check pending orders with Telnyx (they usually finish within seconds)."""
    changed = False
    for row in live(db, org):
        if row.status != "pending" or not row.order_id:
            continue
        try:
            order = telnyx("GET", f"number_orders/{row.order_id}").get("data") or {}
        except NumberError:
            continue
        status = _order_status(order, row.number)
        if status != "pending":
            row.status = status
            if status == "failed":
                row.error = "The phone company couldn't give us this number. Pick another one."
            changed = True
    if changed:
        db.commit()
    return live(db, org)


# ---------------------------------------------------------------- release
def _give_back(row: PhoneNumber) -> None:
    """Return the number to the phone company (it stops ringing)."""
    found = telnyx("GET", "phone_numbers", params={"filter[phone_number]": row.number}).get("data") or []
    for item in found:
        telnyx("DELETE", f"phone_numbers/{item['id']}")


def _drop_voice_app(db: Session, org: Organization) -> None:
    if live(db, org) or not org.telnyx_app_id:
        return
    try:
        telnyx("DELETE", f"texml_applications/{org.telnyx_app_id}")
        org.telnyx_app_id = ""
        db.commit()
    except NumberError:
        log.warning("couldn't delete voice app %s", org.telnyx_app_id)


def release(db: Session, org: Organization, number_id: int) -> PhoneNumber:
    row = db.get(PhoneNumber, number_id)
    if not row or row.org_id != org.id or row.status not in (*LIVE, "failed"):
        raise NumberError("That number isn't on your account.")
    if row.status != "failed":
        _give_back(row)
    row.status, row.released_at = "released", _now()
    db.commit()
    log.info("org %s released %s", org.id, row.number)
    _drop_voice_app(db, org)
    return row


# ---------------------------------------------------------------- businesses that stopped paying
def release_on(org: Organization) -> datetime | None:
    """When a paused business's numbers will be released, or None while its assistant answers."""
    since = plans.paused_since(org)
    return since + timedelta(days=config.PHONE_RELEASE_AFTER_DAYS) if since else None


def _admins(db: Session, org: Organization) -> list[str]:
    return list(db.scalars(select(User.email).where(User.org_id == org.id, User.role.in_(("owner", "admin")))))


def _mail(db: Session, org: Organization, subject: str, heading: str, lines: list[str], button: str) -> None:
    """Best effort: a failed email never stops a release."""
    if not email.enabled():
        return
    from html import escape

    text = "\n\n".join(lines) + f"\n\n{button}: {config.app_url('billing')}"
    html = email.button_message(
        heading, [escape(x) for x in lines], button, config.app_url("billing"), f"Sent by {config.BRAND_NAME}."
    )
    for to in _admins(db, org):
        try:
            email.send(to, subject, text, html)
        except email.EmailError as e:
            log.warning("number email to org %s failed: %s", org.id, e)


def _claim(db: Session, row: PhoneNumber, field, frm, to) -> bool:
    """Atomically move a row from one value to another; False if another worker got there first."""
    done = db.execute(update(PhoneNumber).where(PhoneNumber.id == row.id, field == frm).values({field: to})).rowcount
    db.commit()
    return done == 1


def sweep(db: Session, now: datetime | None = None) -> dict:
    """Warn, then release, the numbers of businesses whose assistant has been paused too long."""
    now = now or _now()
    out = {"warned": 0, "released": 0, "failed": 0}
    org_ids = sorted(set(db.scalars(select(PhoneNumber.org_id).where(PhoneNumber.status.in_(LIVE)))))
    for org_id in org_ids:
        org = db.get(Organization, org_id)
        when = release_on(org) if org else None
        rows = live(db, org) if org else []
        if when is None:  # answering (paid again): forget any old warning
            for row in rows:
                if row.warned_at:
                    row.warned_at = None
            db.commit()
            continue
        nums = ", ".join(pretty(r.number) for r in rows)
        if now >= when:
            gone = []
            for row in rows:
                was = row.status
                if not _claim(db, row, PhoneNumber.status, was, "releasing"):
                    continue
                try:
                    if was == "active":
                        _give_back(row)
                except NumberError as e:
                    log.warning("auto-release of %s failed: %s", row.number, e)
                    _claim(db, row, PhoneNumber.status, "releasing", was)  # try again next hour
                    out["failed"] += 1
                    continue
                row.status, row.released_at = "released", now
                db.commit()
                gone.append(pretty(row.number))
                out["released"] += 1
                log.info("org %s: %s released after the assistant was paused", org.id, row.number)
            if gone:
                _drop_voice_app(db, org)
                _mail(
                    db,
                    org,
                    f"Your {config.BRAND_NAME} phone number was released",
                    "Your phone number was released",
                    [
                        f"Your assistant for {org.name} has been paused for {config.PHONE_RELEASE_AFTER_DAYS} days, "
                        f"so {', '.join(gone)} went back to the phone company and no longer reaches you.",
                        "Your account, documents and history are all still here. Choose a plan to start answering "
                        "again, and get a new number in Website & phone.",
                    ],
                    "Choose a plan",
                )
        elif now >= when - timedelta(days=config.PHONE_RELEASE_WARN_DAYS):
            fresh = [r for r in rows if r.warned_at is None and _claim(db, r, PhoneNumber.warned_at, None, now)]
            if fresh:
                out["warned"] += len(fresh)
                _mail(
                    db,
                    org,
                    f"Keep your {config.BRAND_NAME} phone number: choose a plan by {when:%B %-d}",
                    "Your phone number will be released soon",
                    [
                        f"Your assistant for {org.name} is paused, so calls to {nums} aren't being answered.",
                        f"Choose a plan by {when:%A, %B %-d} to keep {'it' if len(rows) == 1 else 'them'}. "
                        "After that, the number goes back to the phone company and you may not get it back.",
                    ],
                    "Choose a plan",
                )
    return out


def listing(db: Session, org: Organization) -> list[PhoneNumber]:
    """Numbers to show: working, on their way, or failed (until removed)."""
    return list(
        db.scalars(
            select(PhoneNumber)
            .where(PhoneNumber.org_id == org.id, PhoneNumber.status.in_((*LIVE, "failed")))
            .order_by(PhoneNumber.id)
        )
    )


def overview(db: Session, org: Organization) -> dict:
    if enabled():
        refresh(db, org)
    return {
        "enabled": enabled(),
        "numbers": [to_dict(n) for n in listing(db, org)],
        "allowed": allowed(org),
        "countries": [{"code": c, "name": COUNTRY_NAMES.get(c, c)} for c in config.PHONE_COUNTRIES],
        "answering": plans.answering(org),
        "release_on": (lambda d: d.isoformat() if d else None)(release_on(org)),
    }
