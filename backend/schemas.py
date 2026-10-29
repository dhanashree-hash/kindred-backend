"""Pydantic response/request schemas for the backend REST API."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Shared primitives
# ---------------------------------------------------------------------------

class ProfileOut(BaseModel):
    handle: str
    alias: str
    revealed: bool
    name: str
    photo_url: str
    avatar_url: str
    color: str
    label: str
    initials: str


class SessionOut(BaseModel):
    id: int
    starts_at: datetime
    label: str


class WorkshopOut(BaseModel):
    id: int
    studio: str
    title: str
    medium: str
    price: int
    capacity: int
    area: str


class WorkshopCardOut(BaseModel):
    workshop: WorkshopOut
    next_session: SessionOut | None
    spots_left: int
    bookable: bool
    interested_count: int
    interested: list[ProfileOut]
    my_booking_id: int | None


# ---------------------------------------------------------------------------
# Pairs
# ---------------------------------------------------------------------------

class IncomingRequestOut(BaseModel):
    request_id: int
    from_profile: ProfileOut
    workshop: WorkshopOut
    message: str
    when: str


class PairedOut(BaseModel):
    profile: ProfileOut
    workshop: WorkshopOut
    request_id: int


class NeighborOut(BaseModel):
    profile: ProfileOut
    workshop: WorkshopOut
    other_titles: list[str]
    state: str
    request_id: int | None


class PairsPageOut(BaseModel):
    incoming: list[IncomingRequestOut]
    paired: list[PairedOut]
    neighbors: list[NeighborOut]
    focus_workshop_id: int | None


class SendPairRequestIn(BaseModel):
    workshop_id: int
    handle: str
    message: str = Field(default="", max_length=280)


class PairRequestOut(BaseModel):
    request_id: int
    mutual: bool
    message: str


# ---------------------------------------------------------------------------
# Bookings
# ---------------------------------------------------------------------------

class CreateBookingIn(BaseModel):
    session_id: int
    pair_request_id: int | None = None


class BookingOut(BaseModel):
    id: int
    session: SessionOut
    workshop: WorkshopOut
    mode: str
    partner: ProfileOut | None
    me: ProfileOut


class ScheduleRowOut(BaseModel):
    booking_id: int
    session: SessionOut
    workshop: WorkshopOut
    partner: ProfileOut | None


# ---------------------------------------------------------------------------
# Workshops / schedule picker
# ---------------------------------------------------------------------------

class DateOption(BaseModel):
    value: str
    dow: str
    num: int
    selected: bool
    aria: str
    full: bool


class TimeOption(BaseModel):
    session: SessionOut
    left: int
    ok: bool


class PickerOut(BaseModel):
    workshop: WorkshopOut
    pair_id: int | None
    partner: ProfileOut | None
    need: int
    dates: list[DateOption]
    times: list[TimeOption]
    selected_id: int | None
    day_label: str


# ---------------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------------

class ProfileUpdateIn(BaseModel):
    display_name: str = Field(min_length=1, max_length=80)
    photo_url: str = Field(default="", max_length=500)
    location: str = Field(default="", max_length=120)
    bio: str = Field(default="", max_length=500)
    interests: list[str] = Field(default_factory=list)


class MeOut(BaseModel):
    user_id: int
    email: str
    display_name: str
    photo_url: str
    location: str
    bio: str
    interests: list[str]
    profile: ProfileOut
