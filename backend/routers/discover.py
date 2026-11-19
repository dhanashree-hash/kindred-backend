from datetime import datetime

from fastapi import APIRouter, Query

from ..deps import CurrentUser, Db, Lens
from ..logging_setup import log
from ..privacy import handle_for
from ..schemas import WorkshopCardOut, WorkshopOut, SessionOut, ProfileOut
from ..services import booking, catalog, pairing

router = APIRouter(prefix="/api/v1")


def _profile_out(p) -> ProfileOut:
    return ProfileOut(
        handle=p.handle, alias=p.alias, revealed=p.revealed,
        name=p.name, photo_url=p.photo_url, avatar_url=p.avatar_url,
        color=p.color, label=p.label, initials=p.initials,
    )


def _workshop_out(w) -> WorkshopOut:
    return WorkshopOut(id=w.id, studio=w.studio, title=w.title, medium=w.medium,
                       price=w.price, capacity=w.capacity, area=w.area)


def _session_out(s) -> SessionOut:
    return SessionOut(id=s.id, starts_at=s.starts_at, label=s.label)


@router.get("/workshops", response_model=list[WorkshopCardOut])
def list_workshops(
    db: Db,
    user: CurrentUser,
    lens: Lens,
    q: str = "",
    medium: str = "",
    cheap: str = "",
    evening: str = "",
    open_only: str = Query("", alias="open"),
):
    filters = catalog.Filters(
        q=q[:100], medium=medium, cheap=bool(cheap), evening=bool(evening), open_only=bool(open_only)
    )
    cards = catalog.search(db, filters, datetime.now())

    # Fetch all users from auth service for candidate mapping
    from ..auth_client import _auth_url
    import httpx
    try:
        resp = httpx.get(_auth_url("/auth/users"), timeout=5.0)
        all_users = _users_from_response(resp) if resp.status_code == 200 else []
        if resp.status_code != 200:
            log.warning("auth.list_users.failed status=%d", resp.status_code)
    except Exception:
        log.exception("auth.list_users.error")
        all_users = []

    candidates = pairing.candidate_map(db, user, [c.workshop for c in cards], lens, all_users)
    mine = {b.session.workshop_id: b for b in booking.my_bookings(db, user)}
    for c in cards:
        c.interested = [lens.view(u) for u in candidates[c.workshop.id]]
        c.booking = mine.get(c.workshop.id)

    return [
        WorkshopCardOut(
            workshop=_workshop_out(c.workshop),
            next_session=_session_out(c.next_session) if c.next_session else None,
            spots_left=c.spots_left,
            bookable=c.bookable,
            interested_count=len(c.interested),
            interested=[_profile_out(p) for p in c.interested],
            my_booking_id=c.booking.id if c.booking else None,
        )
        for c in cards
    ]


def _users_from_response(resp) -> list:
    """Parse a list of UserClaims from the auth service /auth/users response."""
    from ..models import UserClaims
    return [
        UserClaims(
            user_id=u["user_id"], email=u["email"], display_name=u["display_name"],
            photo_url=u.get("photo_url", ""), location=u.get("location", ""),
            bio=u.get("bio", ""), interests=u.get("interests", []),
        )
        for u in resp.json()
    ]


@router.get("/mediums", response_model=list[str])
def list_mediums(db: Db, user: CurrentUser):
    return catalog.mediums(db)
