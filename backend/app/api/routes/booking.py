"""Booking for the logged-in team: services and hours (admins), appointments and free times (everyone)."""

import json
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.deps import Current, admin, current
from app.db.models import Service
from app.db.session import get_db
from app.schemas import BookingSettingsIn, ServiceIn, StaffBookIn
from app.services import booking

router = APIRouter(tags=["booking"])


def _bad(e: Exception):
    raise HTTPException(400, str(e)) from e


@router.get("/api/booking/settings")
def get_settings(cur: Current = Depends(current), db: Session = Depends(get_db)):
    return booking.settings(cur.org) | {
        "services": [booking.service_dict(s) for s in booking.services(db, cur.org)],
        "today": booking.today(cur.org).isoformat(),
    }


@router.put("/api/booking/settings")
def save_settings(body: BookingSettingsIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    if not booking.valid_timezone(body.timezone):
        raise HTTPException(400, "Choose a time zone from the list, e.g. America/New_York.")
    try:
        rows = booking.clean_hours([h.model_dump() for h in body.hours])
    except booking.BookingError as e:
        _bad(e)
    org = cur.org
    org.booking_enabled, org.timezone = body.enabled, body.timezone
    org.booking_min_notice_hours, org.booking_days_ahead = body.min_notice_hours, body.days_ahead
    org.booking_hours = json.dumps(rows)
    org.booking_reminders = body.reminders
    db.commit()
    return booking.settings(org)


def _service(db: Session, cur: Current, service_id: int) -> Service:
    s = db.get(Service, service_id)
    if not s or s.org_id != cur.org.id:
        raise HTTPException(404, "Service not found.")
    return s


@router.post("/api/booking/services", status_code=201)
def add_service(body: ServiceIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    s = Service(org_id=cur.org.id, **body.model_dump())
    s.name = " ".join(s.name.split())
    db.add(s)
    db.commit()
    return booking.service_dict(s)


@router.put("/api/booking/services/{service_id}")
def edit_service(service_id: int, body: ServiceIn, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    s = _service(db, cur, service_id)
    for k, v in body.model_dump().items():
        setattr(s, k, v)
    s.name = " ".join(s.name.split())
    db.commit()
    return booking.service_dict(s)


@router.delete("/api/booking/services/{service_id}", status_code=204)
def delete_service(service_id: int, cur: Current = Depends(admin), db: Session = Depends(get_db)):
    db.delete(_service(db, cur, service_id))  # past appointments keep the service name
    db.commit()


@router.get("/api/booking/slots")
def slots(
    service_id: int,
    start: date | None = None,
    days: int = Query(7, ge=1, le=31),
    cur: Current = Depends(current),
    db: Session = Depends(get_db),
):
    s = _service(db, cur, service_id)
    return booking.availability(db, cur.org, s, start or booking.today(cur.org), days)


@router.get("/api/booking/calendar")
def calendar_link(cur: Current = Depends(admin), db: Session = Depends(get_db)):
    booking.calendar_token(db, cur.org)
    return {"url": booking.calendar_url(cur.org)}


@router.post("/api/booking/calendar/renew")
def renew_calendar_link(cur: Current = Depends(admin), db: Session = Depends(get_db)):
    """Make a new private link; the old one stops working (use it if the link was shared by mistake)."""
    booking.calendar_token(db, cur.org, renew=True)
    return {"url": booking.calendar_url(cur.org)}


@router.get("/api/appointments")
def list_appointments(
    scope: str = Query("upcoming", pattern=r"^(upcoming|past|cancelled)$"),
    cur: Current = Depends(current),
    db: Session = Depends(get_db),
):
    return booking.list_appointments(db, cur.org, scope)


@router.post("/api/appointments", status_code=201)
def staff_book(body: StaffBookIn, cur: Current = Depends(current), db: Session = Depends(get_db)):
    """Book for a customer who called or walked in."""
    try:
        a = booking.book(
            db,
            cur.org,
            body.service_id,
            body.start,
            body.name,
            body.contact,
            body.note,
            channel="staff",
            by=cur.user,
            check_hours=not body.outside_hours,
        )
    except booking.BookingError as e:
        _bad(e)
    return booking.appointment_dict(a, booking.zone(cur.org))


@router.post("/api/appointments/{appointment_id}/cancel")
def cancel(appointment_id: int, cur: Current = Depends(current), db: Session = Depends(get_db)):
    try:
        a = booking.cancel(db, cur.org, appointment_id)
    except LookupError as e:
        raise HTTPException(404, "Appointment not found.") from e
    return booking.appointment_dict(a, booking.zone(cur.org))
