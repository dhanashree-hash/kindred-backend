"""Seed demo workshop/session data for the backend.

User accounts are seeded by the auth-service. This only creates workshops,
sessions, and the demo pair request / booking data that references user_ids
injected by the caller.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session as DbSession

from .models import Booking, BookingMode, PairRequest, Session, Workshop

# (studio, title, medium, price, capacity, area, [(days from today, hour, minute, label)])
WORKSHOPS = [
    ("Riverside Studio", "Loose Watercolor Landscapes", "Watercolor", 28, 12, "Mission District",
     [(1, 18, 30, "Evening session"), (2, 18, 30, "Evening session"), (4, 18, 30, "Evening session"), (5, 10, 0, "Weekend morning")]),
    ("Kiln & Co.", "Wheel Throwing Basics", "Ceramics", 45, 8, "Valencia Corridor",
     [(1, 10, 0, "Morning session"), (3, 10, 0, "Morning session"), (6, 13, 0, "Afternoon session")]),
    ("Dolores Park Pavilion", "Botanical Ink & Wash", "Watercolor", 24, 10, "Mission Dolores",
     [(2, 17, 30, "After-work session"), (3, 17, 30, "After-work session"), (5, 17, 30, "After-work session")]),
    ("Press Room Collective", "Linocut Print Night", "Printmaking", 32, 10, "Bernal Heights",
     [(4, 19, 0, "Print night"), (6, 19, 0, "Print night")]),
    ("Paper Moon Studio", "Collage & Coffee Morning", "Collage", 18, 14, "Noe Valley",
     [(2, 9, 30, "Coffee morning"), (6, 9, 30, "Coffee morning")]),
]


def seed_workshops(db: DbSession, now: datetime | None = None) -> bool:
    """Seed workshops and sessions. Returns False if already seeded."""
    if db.scalar(select(Workshop.id).limit(1)) is not None:
        return False
    now = now or datetime.now()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)

    workshops = []
    for studio, title, medium, price, capacity, area, sessions in WORKSHOPS:
        w = Workshop(studio=studio, title=title, medium=medium, price=price, capacity=capacity, area=area)
        w.sessions = [
            Session(starts_at=today + timedelta(days=d, hours=h, minutes=m), label=label)
            for d, h, m, label in sessions
        ]
        workshops.append(w)
    db.add_all(workshops)
    db.commit()
    return True


def seed_demo_activity(
    db: DbSession,
    user_ids: dict[str, int],
    now: datetime | None = None,
) -> None:
    """Seed pair requests and bookings given a mapping of email → user_id.

    Called after both auth-service and backend workshops have been seeded.
    """
    now = now or datetime.now()
    wheel = db.scalar(select(Workshop).where(Workshop.title == "Wheel Throwing Basics"))
    if wheel is None:
        return

    priya_id = user_ids.get("priya@example.com")
    jane_id = user_ids.get("jane@example.com")
    if priya_id and jane_id:
        existing = db.scalar(
            select(PairRequest).where(
                PairRequest.from_user_id == priya_id,
                PairRequest.to_user_id == jane_id,
            )
        )
        if not existing:
            db.add(PairRequest(
                from_user_id=priya_id, to_user_id=jane_id, workshop_id=wheel.id,
                message="Want to split a wheel and go halves on clay?",
                created_at=now - timedelta(hours=2),
            ))

    for email in ("maya@example.com", "leo@example.com", "sam@example.com"):
        uid = user_ids.get(email)
        if uid:
            session = min(wheel.sessions, key=lambda s: s.starts_at)
            existing_booking = db.scalar(
                select(Booking).where(Booking.user_id == uid, Booking.session_id == session.id)
            )
            if not existing_booking:
                db.add(Booking(user_id=uid, session_id=session.id, mode=BookingMode.SOLO))
    db.commit()
