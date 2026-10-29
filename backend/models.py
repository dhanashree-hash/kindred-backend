"""Backend domain models.

The User model here is a lightweight projection of the auth-service User.
It carries only the fields the backend domain logic needs — it is populated
from the JWT claims on every request and never used to write auth data.
"""

from __future__ import annotations

import enum
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import DateTime, Enum, ForeignKey, Integer, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


class BookingMode(enum.StrEnum):
    SOLO = "solo"
    PAIR = "pair"


class RequestStatus(enum.StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    DECLINED = "declined"


def _enum(cls: type[enum.Enum]) -> Enum:
    return Enum(cls, native_enum=False, values_callable=lambda e: [m.value for m in e])


@dataclass
class UserClaims:
    """In-memory representation of the authenticated caller, sourced from JWT claims
    verified by the auth service. Never persisted by the backend."""

    user_id: int
    email: str
    display_name: str
    photo_url: str
    location: str
    bio: str
    interests: list[str]

    @property
    def id(self) -> int:
        """Alias so domain code can use user.id consistently."""
        return self.user_id


class Workshop(Base):
    __tablename__ = "workshops"

    id: Mapped[int] = mapped_column(primary_key=True)
    studio: Mapped[str] = mapped_column(String(120))
    title: Mapped[str] = mapped_column(String(160))
    medium: Mapped[str] = mapped_column(String(60), index=True)
    price: Mapped[int] = mapped_column(Integer)
    capacity: Mapped[int] = mapped_column(Integer)
    area: Mapped[str] = mapped_column(String(120), default="")

    sessions: Mapped[list[Session]] = relationship(
        back_populates="workshop", order_by="Session.starts_at", cascade="all, delete-orphan"
    )


class Session(Base):
    __tablename__ = "sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    workshop_id: Mapped[int] = mapped_column(ForeignKey("workshops.id", ondelete="CASCADE"), index=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime)
    label: Mapped[str] = mapped_column(String(80), default="")

    workshop: Mapped[Workshop] = relationship(back_populates="sessions")


class Booking(Base):
    __tablename__ = "bookings"
    __table_args__ = (UniqueConstraint("user_id", "session_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, index=True)  # FK to auth-service; no DB-level constraint
    session_id: Mapped[int] = mapped_column(ForeignKey("sessions.id", ondelete="CASCADE"), index=True)
    mode: Mapped[BookingMode] = mapped_column(_enum(BookingMode), default=BookingMode.SOLO)
    partner_id: Mapped[int | None] = mapped_column(Integer, nullable=True)  # FK to auth-service user
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    session: Mapped[Session] = relationship()


class PairRequest(Base):
    __tablename__ = "pair_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    from_user_id: Mapped[int] = mapped_column(Integer, index=True)
    to_user_id: Mapped[int] = mapped_column(Integer, index=True)
    workshop_id: Mapped[int] = mapped_column(ForeignKey("workshops.id", ondelete="CASCADE"), index=True)
    message: Mapped[str] = mapped_column(String(280), default="")
    status: Mapped[RequestStatus] = mapped_column(_enum(RequestStatus), default=RequestStatus.PENDING)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    responded_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    workshop: Mapped[Workshop] = relationship()
