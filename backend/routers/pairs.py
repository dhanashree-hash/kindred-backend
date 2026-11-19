from fastapi import APIRouter, HTTPException

from ..deps import CurrentUser, Db, Lens
from ..logging_setup import log
from ..models import Workshop
from ..privacy import handle_for
from ..schemas import (
    IncomingRequestOut, NeighborOut, PairedOut, PairRequestOut, PairsPageOut,
    ProfileOut, SendPairRequestIn, WorkshopOut,
)
from ..services import pairing

router = APIRouter(prefix="/api/v1")


def _profile_out(p) -> ProfileOut:
    return ProfileOut(
        handle=p.handle, alias=p.alias, revealed=p.revealed,
        name=p.name, photo_url=p.photo_url, avatar_url=p.avatar_url,
        color=p.color, label=p.label, initials=p.initials,
    )


def _workshop_out(w: Workshop) -> WorkshopOut:
    return WorkshopOut(id=w.id, studio=w.studio, title=w.title, medium=w.medium,
                       price=w.price, capacity=w.capacity, area=w.area)


def _get_all_users(db):
    """Fetch all users from the auth service."""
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


@router.get("/pairs", response_model=PairsPageOut)
def get_pairs(db: Db, user: CurrentUser, lens: Lens, workshop_id: int | None = None):
    focus = db.get(Workshop, workshop_id) if workshop_id else None
    all_users = _get_all_users(db)
    page = pairing.build_pairs_page(db, user, lens, focus, all_users)

    return PairsPageOut(
        incoming=[
            IncomingRequestOut(
                request_id=i.request.id,
                from_profile=_profile_out(i.profile),
                workshop=_workshop_out(i.workshop),
                message=i.request.message,
                when=i.when,
            )
            for i in page.incoming
        ],
        paired=[
            PairedOut(profile=_profile_out(p.profile), workshop=_workshop_out(p.workshop), request_id=p.request_id)
            for p in page.paired
        ],
        neighbors=[
            NeighborOut(
                profile=_profile_out(n.profile), workshop=_workshop_out(n.workshop),
                other_titles=n.other_titles, state=n.state, request_id=n.request_id,
            )
            for n in page.neighbors
        ],
        focus_workshop_id=page.focus.id if page.focus else None,
    )


@router.get("/pairs/incoming/count", response_model=int)
def incoming_count(db: Db, user: CurrentUser):
    return pairing.count_incoming(db, user.id)


@router.post("/pair-requests", response_model=PairRequestOut, status_code=201)
def create_pair_request(body: SendPairRequestIn, db: Db, user: CurrentUser, lens: Lens):
    all_users = _get_all_users(db)
    try:
        req, mutual = pairing.send_request(db, user, lens, body.handle, body.workshop_id, body.message, all_users)
    except pairing.PairError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if mutual:
        msg = "They had already asked you, so you're paired. Names and photos are now visible."
    else:
        msg = "Request sent. They only see your alias until they accept."
    return PairRequestOut(request_id=req.id, mutual=mutual, message=msg)


@router.post("/pair-requests/{request_id}/accept", response_model=PairRequestOut)
def accept_pair_request(request_id: int, db: Db, user: CurrentUser, lens: Lens):
    all_users = _get_all_users(db)
    try:
        req = pairing.respond(db, user, lens, request_id, accept=True)
    except pairing.PairError as e:
        raise HTTPException(status_code=422, detail=str(e))
    other = lens.view(next(u for u in all_users if u.id == req.from_user_id))
    return PairRequestOut(
        request_id=req.id, mutual=False,
        message=f"Accepted. You and {other.name} can now see each other.",
    )


@router.post("/pair-requests/{request_id}/decline", response_model=PairRequestOut)
def decline_pair_request(request_id: int, db: Db, user: CurrentUser, lens: Lens):
    try:
        req = pairing.respond(db, user, lens, request_id, accept=False)
    except pairing.PairError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return PairRequestOut(request_id=req.id, mutual=False, message="Hidden for now. They aren't notified.")


@router.delete("/pair-requests/{request_id}", status_code=204)
def withdraw_pair_request(request_id: int, db: Db, user: CurrentUser):
    try:
        pairing.withdraw(db, user, request_id)
    except pairing.PairError as e:
        raise HTTPException(status_code=422, detail=str(e))
