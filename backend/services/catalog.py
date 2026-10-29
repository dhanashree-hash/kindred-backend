from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session as DbSession, selectinload

from ..models import Booking, Session, Workshop

EVENING_FROM_HOUR = 17
CHEAP_BELOW = 30


@dataclass
class Filters:
    q: str = ""
    medium: str = ""
    cheap: bool = False
    evening: bool = False
    open_only: bool = False

    @property
    def any_toggle(self) -> bool:
        return self.cheap or self.evening or self.open_only


def seats_taken(db: DbSession, session_ids: list[int]) -> dict[int, int]:
    if not session_ids:
        return {}
    rows = db.execute(
        select(Booking.session_id, func.count())
        .where(Booking.session_id.in_(session_ids))
        .group_by(Booking.session_id)
    ).all()
    return dict(rows)


def mediums(db: DbSession) -> list[str]:
    return list(db.scalars(select(Workshop.medium).distinct().order_by(Workshop.medium)))


@dataclass
class WorkshopCard:
    workshop: Workshop
    next_session: Session | None
    spots_left: int
    bookable: bool
    interested: list = field(default_factory=list)  # list[Profile]
    booking: Booking | None = None


def upcoming(workshop: Workshop, now: datetime) -> list[Session]:
    return [s for s in workshop.sessions if s.starts_at > now]


def search(db: DbSession, filters: Filters, now: datetime) -> list[WorkshopCard]:
    workshops = db.scalars(
        select(Workshop).options(selectinload(Workshop.sessions)).order_by(Workshop.id)
    ).all()
    all_ids = [s.id for w in workshops for s in w.sessions]
    taken = seats_taken(db, all_ids)
    q = filters.q.strip().casefold()

    cards = []
    for w in workshops:
        if filters.medium and w.medium.casefold() != filters.medium.casefold():
            continue
        if q and q not in f"{w.title} {w.studio} {w.area} {w.medium}".casefold():
            continue
        if filters.cheap and w.price >= CHEAP_BELOW:
            continue
        sessions = upcoming(w, now)
        if filters.evening and not any(s.starts_at.hour >= EVENING_FROM_HOUR for s in sessions):
            continue
        with_room = [s for s in sessions if w.capacity - taken.get(s.id, 0) > 0]
        if filters.open_only and not with_room:
            continue
        shown = (with_room or sessions or [None])[0]
        left = w.capacity - taken.get(shown.id, 0) if shown else 0
        cards.append(WorkshopCard(w, shown, left, bool(with_room)))
    return cards
