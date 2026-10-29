from __future__ import annotations

import threading
from datetime import datetime, time

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession, joinedload

from ..models import Booking, BookingMode, Session, UserClaims
from . import pairing
from .catalog import seats_taken

_write_lock = threading.Lock()


class BookingError(Exception):
    pass


def spots_left(db: DbSession, session: Session) -> int:
    return session.workshop.capacity - seats_taken(db, [session.id]).get(session.id, 0)


def _bookings_in_workshop(db: DbSession, user_id: int, workshop_id: int) -> list[Booking]:
    return list(
        db.scalars(
            select(Booking)
            .join(Session, Booking.session_id == Session.id)
            .where(Booking.user_id == user_id, Session.workshop_id == workshop_id)
        )
    )


def _detach_partner(db: DbSession, booking: Booking) -> None:
    if booking.partner_id is None:
        return
    other = db.scalar(
        select(Booking).where(
            Booking.user_id == booking.partner_id,
            Booking.session_id == booking.session_id,
        )
    )
    if other is not None and other.partner_id == booking.user_id:
        other.mode, other.partner_id = BookingMode.SOLO, None


def create_booking(
    db: DbSession,
    user: UserClaims,
    session_id: int,
    pair_request_id: int | None,
    all_users: list[UserClaims],
) -> Booking:
    with _write_lock:
        try:
            return _create(db, user, session_id, pair_request_id, all_users)
        except Exception:
            db.rollback()
            raise


def _create(
    db: DbSession,
    user: UserClaims,
    session_id: int,
    pair_request_id: int | None,
    all_users: list[UserClaims],
) -> Booking:
    session = db.get(Session, session_id)
    if session is None:
        raise BookingError("That session doesn't exist.")
    if session.starts_at <= datetime.now():
        raise BookingError("That session has already started.")

    partner: UserClaims | None = None
    if pair_request_id is not None:
        try:
            _, partner = pairing.accepted_pair(db, user, pair_request_id, all_users)
        except pairing.PairError as e:
            raise BookingError(str(e)) from e

    workshop_id = session.workshop_id
    for old in _bookings_in_workshop(db, user.id, workshop_id):
        _detach_partner(db, old)
        db.delete(old)

    if partner is not None:
        for theirs in _bookings_in_workshop(db, partner.id, workshop_id):
            if theirs.session_id != session.id or theirs.mode == BookingMode.PAIR:
                raise BookingError(
                    "Your pair already has a spot in this workshop. Ask them to cancel it first."
                )
            db.delete(theirs)
    db.flush()

    need = 2 if partner else 1
    if spots_left(db, session) < need:
        raise BookingError(
            "Not enough spots left in that session." if need == 2 else "That session is full."
        )

    mode = BookingMode.PAIR if partner else BookingMode.SOLO
    mine = Booking(
        user_id=user.id,
        session_id=session.id,
        mode=mode,
        partner_id=partner.id if partner else None,
    )
    db.add(mine)
    if partner:
        db.add(Booking(user_id=partner.id, session_id=session.id, mode=mode, partner_id=user.id))
    db.commit()
    return mine


def cancel_booking(db: DbSession, user: UserClaims, booking_id: int) -> Session:
    with _write_lock:
        booking = db.get(Booking, booking_id)
        if booking is None or booking.user_id != user.id:
            raise BookingError("That booking doesn't exist.")
        session = booking.session
        _detach_partner(db, booking)
        db.delete(booking)
        db.commit()
        return session


def my_bookings(db: DbSession, user: UserClaims) -> list[Booking]:
    today = datetime.combine(datetime.now().date(), time.min)
    return list(
        db.scalars(
            select(Booking)
            .join(Session, Booking.session_id == Session.id)
            .where(Booking.user_id == user.id, Session.starts_at >= today)
            .options(
                joinedload(Booking.session).joinedload(Session.workshop),
            )
            .order_by(Session.starts_at)
        ).unique()
    )


def get_my_booking(db: DbSession, user: UserClaims, booking_id: int) -> Booking:
    booking = db.scalar(
        select(Booking)
        .where(Booking.id == booking_id, Booking.user_id == user.id)
        .options(joinedload(Booking.session).joinedload(Session.workshop))
    )
    if booking is None:
        raise BookingError("That booking doesn't exist.")
    return booking
