from datetime import datetime

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from ..deps import CurrentUser, Db, Lens
from ..logging_setup import log
from ..models import Session, Workshop
from ..privacy import handle_for
from ..schemas import (
    BookingOut, CreateBookingIn, DateOption, MeOut, PickerOut,
    ProfileOut, ScheduleRowOut, SessionOut, TimeOption, WorkshopOut,
)
from ..services import booking, catalog, pairing

router = APIRouter(prefix="/api/v1")

FMT_TIME_MAP = {0: "12", **{i: str(i) for i in range(1, 13)}}


def _fmt_time(dt: datetime) -> str:
    h = dt.hour % 12 or 12
    return f"{h}:{dt.minute:02d} {'PM' if dt.hour >= 12 else 'AM'}"


def _fmt_day(dt) -> str:
    return f"{dt:%a}, {dt:%b} {dt.day}"


def _profile_out(p) -> ProfileOut:
    return ProfileOut(
        handle=p.handle, alias=p.alias, revealed=p.revealed,
        name=p.name, photo_url=p.photo_url, avatar_url=p.avatar_url,
        color=p.color, label=p.label, initials=p.initials,
    )


def _workshop_out(w: Workshop) -> WorkshopOut:
    return WorkshopOut(id=w.id, studio=w.studio, title=w.title, medium=w.medium,
                       price=w.price, capacity=w.capacity, area=w.area)


def _session_out(s: Session) -> SessionOut:
    return SessionOut(id=s.id, starts_at=s.starts_at, label=s.label)


def _get_all_users(app_state):
    from ..auth_client import _auth_url
    import httpx
    try:
        resp = httpx.get(_auth_url("/auth/users"), timeout=5.0)
        if resp.status_code == 200:
            from ..models import UserClaims
            return [
                UserClaims(
                    user_id=u["user_id"], email=u["email"], display_name=u["display_name"],
                    photo_url=u.get("photo_url", ""), location=u.get("location", ""),
                    bio=u.get("bio", ""), interests=u.get("interests", []),
                )
                for u in resp.json()
            ]
        log.warning("auth.list_users.failed status=%d", resp.status_code)
    except Exception:
        log.exception("auth.list_users.error")
    return []


def _partner_for(db, user, lens, pair_request_id: int | None, all_users):
    if pair_request_id is None:
        return None, None
    try:
        req, other = pairing.accepted_pair(db, user, pair_request_id, all_users)
    except pairing.PairError:
        raise HTTPException(status_code=404, detail="Pair not found")
    return req.id, lens.view(other)


def _picker_context(db, workshop: Workshop, date: str, pair_id, partner, need: int) -> dict:
    now = datetime.now()
    sessions = catalog.upcoming(workshop, now)
    taken = catalog.seats_taken(db, [s.id for s in sessions])
    rows = [
        {"session": s, "left": workshop.capacity - taken.get(s.id, 0),
         "ok": workshop.capacity - taken.get(s.id, 0) >= need}
        for s in sessions
    ]
    days = sorted({r["session"].starts_at.date() for r in rows})
    chosen = next((d for d in days if d.isoformat() == date), None)
    if chosen is None:
        chosen = next((d for d in days if any(r["ok"] for r in rows if r["session"].starts_at.date() == d)), None)
        chosen = chosen or (days[0] if days else None)
    day_rows = [r for r in rows if r["session"].starts_at.date() == chosen]
    selected = next((r["session"].id for r in day_rows if r["ok"]), None)
    return {
        "workshop": workshop,
        "pair_id": pair_id,
        "partner": partner,
        "need": need,
        "dates": [
            DateOption(
                value=d.isoformat(), dow=f"{d:%a}", num=d.day, selected=d == chosen,
                aria=f"{d:%A} {d:%B} {d.day}",
                full=not any(r["ok"] for r in rows if r["session"].starts_at.date() == d),
            )
            for d in days
        ],
        "times": [
            TimeOption(session=_session_out(r["session"]), left=r["left"], ok=r["ok"])
            for r in day_rows
        ],
        "selected_id": selected,
        "day_label": _fmt_day(chosen) if chosen else "",
    }


@router.get("/workshops/{workshop_id}/schedule", response_model=PickerOut)
def workshop_schedule(
    workshop_id: int, db: Db, user: CurrentUser, lens: Lens,
    pair: int | None = None, date: str = "",
):
    workshop = db.get(Workshop, workshop_id)
    if workshop is None:
        raise HTTPException(status_code=404, detail="Workshop not found")
    all_users = _get_all_users(None)
    pair_id, partner = _partner_for(db, user, lens, pair, all_users)
    need = 2 if partner else 1
    ctx = _picker_context(db, workshop, date, pair_id, partner, need)
    return PickerOut(
        workshop=_workshop_out(ctx["workshop"]),
        pair_id=ctx["pair_id"],
        partner=_profile_out(ctx["partner"]) if ctx["partner"] else None,
        need=ctx["need"],
        dates=ctx["dates"],
        times=ctx["times"],
        selected_id=ctx["selected_id"],
        day_label=ctx["day_label"],
    )


@router.post("/bookings", response_model=BookingOut, status_code=201)
def create_booking(body: CreateBookingIn, db: Db, user: CurrentUser, lens: Lens):
    all_users = _get_all_users(None)
    try:
        created = booking.create_booking(db, user, body.session_id, body.pair_request_id, all_users)
    except booking.BookingError as e:
        raise HTTPException(status_code=422, detail=str(e))

    partner_profile = None
    if created.partner_id:
        partner_user = next((u for u in all_users if u.id == created.partner_id), None)
        if partner_user:
            partner_profile = _profile_out(lens.view(partner_user))

    return BookingOut(
        id=created.id,
        session=_session_out(created.session),
        workshop=_workshop_out(created.session.workshop),
        mode=created.mode,
        partner=partner_profile,
        me=_profile_out(lens.view(user)),
    )


@router.get("/bookings/{booking_id}", response_model=BookingOut)
def get_booking(booking_id: int, db: Db, user: CurrentUser, lens: Lens):
    all_users = _get_all_users(None)
    try:
        mine = booking.get_my_booking(db, user, booking_id)
    except booking.BookingError:
        raise HTTPException(status_code=404, detail="Booking not found")

    partner_profile = None
    if mine.partner_id:
        partner_user = next((u for u in all_users if u.id == mine.partner_id), None)
        if partner_user:
            partner_profile = _profile_out(lens.view(partner_user))

    return BookingOut(
        id=mine.id,
        session=_session_out(mine.session),
        workshop=_workshop_out(mine.session.workshop),
        mode=mine.mode,
        partner=partner_profile,
        me=_profile_out(lens.view(user)),
    )


@router.get("/schedule", response_model=list[ScheduleRowOut])
def my_schedule(db: Db, user: CurrentUser, lens: Lens):
    all_users = _get_all_users(None)
    rows = []
    for b in booking.my_bookings(db, user):
        partner_profile = None
        if b.partner_id:
            partner_user = next((u for u in all_users if u.id == b.partner_id), None)
            if partner_user:
                partner_profile = _profile_out(lens.view(partner_user))
        rows.append(ScheduleRowOut(
            booking_id=b.id,
            session=_session_out(b.session),
            workshop=_workshop_out(b.session.workshop),
            partner=partner_profile,
        ))
    return rows


@router.delete("/bookings/{booking_id}", status_code=204)
def cancel_booking(booking_id: int, db: Db, user: CurrentUser):
    try:
        booking.cancel_booking(db, user, booking_id)
    except booking.BookingError as e:
        raise HTTPException(status_code=422, detail=str(e))
