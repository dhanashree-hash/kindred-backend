from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import or_, select
from sqlalchemy.orm import Session as DbSession

from .. import config
from ..models import Booking, BookingMode, PairRequest, RequestStatus, Session, UserClaims, Workshop
from ..privacy import PrivacyLens, Profile, handle_for


class PairError(Exception):
    pass


def interested_in(user: UserClaims, workshop: Workshop) -> bool:
    return workshop.medium.casefold() in {i.casefold() for i in (user.interests or [])}


def candidate_map(
    db: DbSession,
    viewer: UserClaims,
    workshops: list[Workshop],
    lens: PrivacyLens,
    all_users: list[UserClaims],
) -> dict[int, list[UserClaims]]:
    """Other users who could pair with `viewer` for each workshop.

    `all_users` is a list of UserClaims fetched from the auth service by the
    caller; the backend never queries the users table directly.
    """
    others = sorted(
        [u for u in all_users if u.id != viewer.id],
        key=lambda u: handle_for(u.id),
    )
    ids = [w.id for w in workshops]
    paired_rows = db.execute(
        select(Booking.user_id, Session.workshop_id)
        .join(Session, Booking.session_id == Session.id)
        .where(Booking.mode == BookingMode.PAIR, Session.workshop_id.in_(ids))
    ).all()
    paired = {(u, w) for u, w in paired_rows}
    declined = set(
        db.scalars(
            select(PairRequest.from_user_id).where(
                PairRequest.to_user_id == viewer.id,
                PairRequest.status == RequestStatus.DECLINED,
            )
        )
    )
    revealed = lens.revealed_ids

    out: dict[int, list[UserClaims]] = {}
    for w in workshops:
        out[w.id] = [
            u
            for u in others
            if u.id not in revealed
            and interested_in(u, w)
            and (u.id, w.id) not in paired
            and u.id not in declined
        ]
    return out


def requests_involving(db: DbSession, user_id: int) -> list[PairRequest]:
    return list(
        db.scalars(
            select(PairRequest)
            .where(or_(PairRequest.from_user_id == user_id, PairRequest.to_user_id == user_id))
            .order_by(PairRequest.created_at.desc(), PairRequest.id.desc())
        )
    )


def count_incoming(db: DbSession, user_id: int) -> int:
    return len(
        db.scalars(
            select(PairRequest.id).where(
                PairRequest.to_user_id == user_id,
                PairRequest.status == RequestStatus.PENDING,
            )
        ).all()
    )


def _between(
    requests: list[PairRequest], a: int, b: int, workshop_id: int | None = None
) -> list[PairRequest]:
    return [
        r
        for r in requests
        if {r.from_user_id, r.to_user_id} == {a, b}
        and (workshop_id is None or r.workshop_id == workshop_id)
    ]


def ago(then: datetime, now: datetime | None = None) -> str:
    secs = int(((now or datetime.now()) - then).total_seconds())
    if secs < 90:
        return "just now"
    if secs < 3600:
        return f"{secs // 60}m ago"
    if secs < 86400:
        return f"{secs // 3600}h ago"
    return f"{secs // 86400}d ago"


@dataclass
class IncomingView:
    request: PairRequest
    profile: Profile
    workshop: Workshop
    when: str


@dataclass
class PairedView:
    profile: Profile
    workshop: Workshop
    request_id: int


@dataclass
class NeighborView:
    profile: Profile
    workshop: Workshop
    other_titles: list[str]
    state: str  # "none" | "sent"
    request_id: int | None = None


@dataclass
class PairsPage:
    incoming: list[IncomingView]
    paired: list[PairedView]
    neighbors: list[NeighborView]
    focus: Workshop | None


def build_pairs_page(
    db: DbSession,
    viewer: UserClaims,
    lens: PrivacyLens,
    focus: Workshop | None,
    all_users: list[UserClaims],
) -> PairsPage:
    workshops = list(db.scalars(select(Workshop).order_by(Workshop.id)))
    by_id = {w.id: w for w in workshops}
    users_by_id = {u.id: u for u in all_users}
    requests = requests_involving(db, viewer.id)

    incoming = []
    for r in requests:
        if r.to_user_id == viewer.id and r.status == RequestStatus.PENDING:
            from_user = users_by_id.get(r.from_user_id)
            if from_user and r.workshop_id in by_id:
                incoming.append(
                    IncomingView(r, lens.view(from_user), by_id[r.workshop_id], ago(r.created_at))
                )
    incoming_from = {i.request.from_user_id for i in incoming}

    paired, seen = [], set()
    for r in requests:
        if r.status != RequestStatus.ACCEPTED:
            continue
        other_id = r.to_user_id if r.from_user_id == viewer.id else r.from_user_id
        other = users_by_id.get(other_id)
        if other is None or other_id in seen:
            continue
        seen.add(other_id)
        workshop = focus or by_id.get(r.workshop_id)
        if workshop:
            paired.append(PairedView(lens.view(other), workshop, r.id))

    cmap = candidate_map(db, viewer, [focus] if focus else workshops, lens, all_users)
    neighbors: dict[int, NeighborView] = {}
    for w in [focus] if focus else workshops:
        for u in cmap[w.id]:
            if u.id in incoming_from or u.id in neighbors:
                continue
            sent = [r for r in _between(requests, viewer.id, u.id) if r.from_user_id == viewer.id]
            mine = [r for r in sent if r.workshop_id == w.id] or [
                r for r in sent if r.status == RequestStatus.DECLINED
            ]
            titles = [x.title for x in workshops if x.id != w.id and interested_in(u, x)]
            neighbors[u.id] = NeighborView(
                lens.view(u), w, titles, "sent" if mine else "none", mine[0].id if mine else None
            )
    ordered = sorted(neighbors.values(), key=lambda n: n.profile.handle)
    return PairsPage(incoming, paired, ordered, focus)


def send_request(
    db: DbSession,
    viewer: UserClaims,
    lens: PrivacyLens,
    handle: str,
    workshop_id: int,
    message: str,
    all_users: list[UserClaims],
) -> tuple[PairRequest, bool]:
    workshop = db.get(Workshop, workshop_id)
    if workshop is None:
        raise PairError("That workshop doesn't exist.")
    target = next(
        (
            u
            for u in candidate_map(db, viewer, [workshop], lens, all_users)[workshop.id]
            if handle_for(u.id) == handle
        ),
        None,
    )
    if target is None:
        raise PairError("That neighbor isn't available for this workshop.")

    requests = requests_involving(db, viewer.id)
    for r in _between(requests, viewer.id, target.id):
        if r.from_user_id == viewer.id and (
            r.workshop_id == workshop.id or r.status == RequestStatus.DECLINED
        ):
            return r, False
    for r in _between(requests, viewer.id, target.id, workshop.id):
        if r.from_user_id != viewer.id and r.status == RequestStatus.PENDING:
            r.status, r.responded_at = RequestStatus.ACCEPTED, datetime.now()
            db.commit()
            lens.forget()
            return r, True

    pending = sum(1 for r in requests if r.from_user_id == viewer.id and r.status == RequestStatus.PENDING)
    if pending >= config.MAX_PENDING_REQUESTS:
        raise PairError("You have a lot of open requests. Wait for some replies first.")

    req = PairRequest(
        from_user_id=viewer.id,
        to_user_id=target.id,
        workshop_id=workshop.id,
        message=message.strip()[:280],
    )
    db.add(req)
    db.commit()
    return req, False


def respond(
    db: DbSession,
    viewer: UserClaims,
    lens: PrivacyLens,
    request_id: int,
    accept: bool,
) -> PairRequest:
    req = db.get(PairRequest, request_id)
    if req is None or req.to_user_id != viewer.id or req.status != RequestStatus.PENDING:
        raise PairError("That request is no longer available.")
    req.status = RequestStatus.ACCEPTED if accept else RequestStatus.DECLINED
    req.responded_at = datetime.now()
    db.commit()
    lens.forget()
    return req


def withdraw(db: DbSession, viewer: UserClaims, request_id: int) -> None:
    req = db.get(PairRequest, request_id)
    if req is None or req.from_user_id != viewer.id or req.status == RequestStatus.ACCEPTED:
        raise PairError("That request can't be withdrawn.")
    if req.status == RequestStatus.PENDING:
        db.delete(req)
        db.commit()


def accepted_pair(
    db: DbSession, viewer: UserClaims, request_id: int, all_users: list[UserClaims]
) -> tuple[PairRequest, UserClaims]:
    req = db.get(PairRequest, request_id)
    if req is None or req.status != RequestStatus.ACCEPTED or viewer.id not in (
        req.from_user_id, req.to_user_id
    ):
        raise PairError("You can only book with someone who accepted your request.")
    other_id = req.to_user_id if req.from_user_id == viewer.id else req.from_user_id
    other = next((u for u in all_users if u.id == other_id), None)
    if other is None:
        raise PairError("Could not find the other user.")
    return req, other
