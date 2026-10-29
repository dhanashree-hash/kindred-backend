"""Backend REST API tests — covers workshops, pairs, bookings, profile, avatars."""

from datetime import datetime

import pytest
from sqlalchemy import select

from backend.models import Booking, BookingMode, PairRequest, RequestStatus
from backend.privacy import alias_for, handle_for

from .conftest import (
    ALL_USERS, _USER_BY_EMAIL, auth_headers, first_future_session, make_access_token, workshop_by_title,
)


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------

def test_protected_routes_require_bearer_token(client):
    for url in ("/api/v1/workshops", "/api/v1/pairs", "/api/v1/schedule", "/api/v1/me"):
        assert client.get(url).status_code in (401, 403), url


def test_invalid_token_is_rejected(client):
    r = client.get("/api/v1/workshops", headers={"Authorization": "Bearer not.a.token"})
    assert r.status_code == 401


def test_token_for_unknown_user_is_rejected(client):
    token = make_access_token(user_id=99999)
    r = client.get("/api/v1/workshops", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401


# ---------------------------------------------------------------------------
# Workshop discovery
# ---------------------------------------------------------------------------

def test_list_workshops_returns_all(as_client):
    jane = as_client("jane@example.com")
    r = jane.get("/api/v1/workshops")
    assert r.status_code == 200
    titles = [c["workshop"]["title"] for c in r.json()]
    assert "Loose Watercolor Landscapes" in titles
    assert "Wheel Throwing Basics" in titles
    assert len(titles) == 5


def test_filter_by_medium(as_client):
    jane = as_client("jane@example.com")
    r = jane.get("/api/v1/workshops?medium=Ceramics")
    assert r.status_code == 200
    titles = [c["workshop"]["title"] for c in r.json()]
    assert "Wheel Throwing Basics" in titles
    assert all(c["workshop"]["medium"] == "Ceramics" for c in r.json())


def test_filter_cheap(as_client):
    jane = as_client("jane@example.com")
    r = jane.get("/api/v1/workshops?cheap=1")
    assert r.status_code == 200
    for c in r.json():
        assert c["workshop"]["price"] < 30


def test_filter_by_query(as_client):
    jane = as_client("jane@example.com")
    r = jane.get("/api/v1/workshops?q=linocut")
    assert r.status_code == 200
    titles = [c["workshop"]["title"] for c in r.json()]
    assert "Linocut Print Night" in titles
    assert len(titles) == 1


def test_filter_no_match(as_client):
    jane = as_client("jane@example.com")
    r = jane.get("/api/v1/workshops?q=zzznomatch")
    assert r.status_code == 200
    assert r.json() == []


def test_list_mediums(as_client):
    jane = as_client("jane@example.com")
    r = jane.get("/api/v1/mediums")
    assert r.status_code == 200
    assert "Ceramics" in r.json()
    assert "Watercolor" in r.json()


# ---------------------------------------------------------------------------
# Privacy — neighbors shown as alias only
# ---------------------------------------------------------------------------

def test_workshop_interested_users_are_aliases_not_real_names(as_client):
    jane = as_client("jane@example.com")
    r = jane.get("/api/v1/workshops")
    assert r.status_code == 200
    for card in r.json():
        for profile in card["interested"]:
            assert profile["revealed"] is False
            assert profile["name"] == ""
            assert "@" not in profile["alias"]


def test_workshop_schedule_returns_picker(as_client, db):
    jane = as_client("jane@example.com")
    w = workshop_by_title(db, "Loose Watercolor Landscapes")
    r = jane.get(f"/api/v1/workshops/{w.id}/schedule")
    assert r.status_code == 200
    body = r.json()
    assert body["workshop"]["title"] == "Loose Watercolor Landscapes"
    assert len(body["dates"]) > 0


# ---------------------------------------------------------------------------
# Pair requests
# ---------------------------------------------------------------------------

def test_get_pairs_page(as_client):
    jane = as_client("jane@example.com")
    r = jane.get("/api/v1/pairs")
    assert r.status_code == 200
    body = r.json()
    assert "incoming" in body and "paired" in body and "neighbors" in body


def test_incoming_pair_request_visible_to_recipient(as_client):
    # Priya sent jane a request (seeded)
    jane = as_client("jane@example.com")
    r = jane.get("/api/v1/pairs")
    assert r.status_code == 200
    incoming = r.json()["incoming"]
    assert len(incoming) == 1
    assert "split a wheel" in incoming[0]["message"]
    # Sender shown as alias only
    assert incoming[0]["from_profile"]["revealed"] is False


def test_incoming_count(as_client):
    jane = as_client("jane@example.com")
    r = jane.get("/api/v1/pairs/incoming/count")
    assert r.status_code == 200
    assert r.json() == 1


def test_send_pair_request(as_client, db):
    jane = as_client("jane@example.com")
    maya = _USER_BY_EMAIL["maya@example.com"]
    w = workshop_by_title(db, "Loose Watercolor Landscapes")
    r = jane.post("/api/v1/pair-requests", json={
        "workshop_id": w.id,
        "handle": handle_for(maya.user_id),
        "message": "Coffee first?",
    })
    assert r.status_code == 201
    body = r.json()
    assert body["mutual"] is False
    assert "Request sent" in body["message"]
    assert db.scalar(select(PairRequest).where(
        PairRequest.from_user_id == 1, PairRequest.to_user_id == maya.user_id
    )) is not None


def test_send_request_to_unknown_handle_returns_422(as_client, db):
    jane = as_client("jane@example.com")
    w = workshop_by_title(db, "Loose Watercolor Landscapes")
    r = jane.post("/api/v1/pair-requests", json={
        "workshop_id": w.id,
        "handle": "000000000000",
        "message": "",
    })
    assert r.status_code == 422


def test_accept_pair_request(as_client, db):
    jane = as_client("jane@example.com")
    req = db.scalar(select(PairRequest))
    r = jane.post(f"/api/v1/pair-requests/{req.id}/accept")
    assert r.status_code == 200
    assert "can now see each other" in r.json()["message"]
    db.expire_all()
    assert db.get(PairRequest, req.id).status == RequestStatus.ACCEPTED


def test_decline_pair_request(as_client, db):
    jane = as_client("jane@example.com")
    req = db.scalar(select(PairRequest))
    r = jane.post(f"/api/v1/pair-requests/{req.id}/decline")
    assert r.status_code == 200
    db.expire_all()
    assert db.get(PairRequest, req.id).status == RequestStatus.DECLINED


def test_only_recipient_can_accept(as_client, db):
    maya = as_client("maya@example.com")  # not the recipient
    req = db.scalar(select(PairRequest))
    maya.post(f"/api/v1/pair-requests/{req.id}/accept")
    db.expire_all()
    assert db.get(PairRequest, req.id).status == RequestStatus.PENDING


def test_withdraw_pair_request(as_client, db):
    # priya's request is pending — she can withdraw it
    priya = as_client("priya@example.com")
    req = db.scalar(select(PairRequest))
    assert req is not None
    req_id = req.id
    r = priya.delete(f"/api/v1/pair-requests/{req_id}")
    assert r.status_code == 204
    db.expire_all()
    # pending rows are deleted; nothing remains
    remaining = db.scalar(select(PairRequest).where(PairRequest.id == req_id))
    assert remaining is None


def test_mutual_pair_request_auto_accepts(as_client, db):
    # jane sends to maya, then maya sends back to jane for same workshop
    jane = as_client("jane@example.com")
    maya = as_client("maya@example.com")
    w = workshop_by_title(db, "Loose Watercolor Landscapes")

    jane.post("/api/v1/pair-requests", json={
        "workshop_id": w.id, "handle": handle_for(2), "message": ""  # maya id=2
    })
    r = maya.post("/api/v1/pair-requests", json={
        "workshop_id": w.id, "handle": handle_for(1), "message": ""  # jane id=1
    })
    assert r.status_code == 201
    assert r.json()["mutual"] is True


# ---------------------------------------------------------------------------
# Bookings
# ---------------------------------------------------------------------------

def test_solo_booking(as_client, db):
    jane = as_client("jane@example.com")
    s = first_future_session(db, "Loose Watercolor Landscapes")
    r = jane.post("/api/v1/bookings", json={"session_id": s.id})
    assert r.status_code == 201
    body = r.json()
    assert body["mode"] == "solo"
    assert body["partner"] is None
    assert body["workshop"]["title"] == "Loose Watercolor Landscapes"


def test_cancel_booking(as_client, db):
    jane = as_client("jane@example.com")
    s = first_future_session(db, "Loose Watercolor Landscapes")
    booking_id = jane.post("/api/v1/bookings", json={"session_id": s.id}).json()["id"]
    r = jane.delete(f"/api/v1/bookings/{booking_id}")
    assert r.status_code == 204
    assert db.scalar(select(Booking).where(Booking.id == booking_id)) is None


def test_booking_respects_capacity(as_client, db):
    w = workshop_by_title(db, "Loose Watercolor Landscapes")
    w.capacity = 1
    db.commit()
    s = first_future_session(db, "Loose Watercolor Landscapes")
    assert as_client("jane@example.com").post("/api/v1/bookings", json={"session_id": s.id}).status_code == 201
    r = as_client("maya@example.com").post("/api/v1/bookings", json={"session_id": s.id})
    assert r.status_code == 422
    assert len(db.scalars(select(Booking).where(Booking.session_id == s.id)).all()) == 1


def test_pair_booking(as_client, db):
    # Accept the seeded pair request between priya and jane
    jane = as_client("jane@example.com")
    req = db.scalar(select(PairRequest))
    jane.post(f"/api/v1/pair-requests/{req.id}/accept")
    db.expire_all()

    w = workshop_by_title(db, "Wheel Throwing Basics")
    # Use a session that has no prior bookings (seeded bookings are on sessions[0])
    sessions_with_no_bookings = [
        s for s in w.sessions
        if s.starts_at > datetime.now()
        and db.scalar(select(Booking).where(Booking.session_id == s.id)) is None
    ]
    assert sessions_with_no_bookings, "Expected at least one empty session"
    s = sessions_with_no_bookings[0]

    r = jane.post("/api/v1/bookings", json={"session_id": s.id, "pair_request_id": req.id})
    assert r.status_code == 201
    body = r.json()
    assert body["mode"] == "pair"
    assert body["partner"] is not None

    rows = db.scalars(select(Booking).where(Booking.session_id == s.id)).all()
    assert len(rows) == 2
    assert all(b.mode == BookingMode.PAIR for b in rows)


def test_pair_booking_requires_accepted_request(as_client, db):
    jane = as_client("jane@example.com")
    req = db.scalar(select(PairRequest))  # still pending
    s = first_future_session(db, "Wheel Throwing Basics")
    r = jane.post("/api/v1/bookings", json={"session_id": s.id, "pair_request_id": req.id})
    assert r.status_code == 422


def test_rebooking_same_workshop_replaces_booking(as_client, db):
    jane = as_client("jane@example.com")
    w = workshop_by_title(db, "Loose Watercolor Landscapes")
    sessions = sorted(
        (s for s in w.sessions if s.starts_at > datetime.now()), key=lambda s: s.starts_at
    )
    first, second = sessions[0], sessions[1]
    jane.post("/api/v1/bookings", json={"session_id": first.id})
    jane.post("/api/v1/bookings", json={"session_id": second.id})
    bookings = db.scalars(select(Booking).where(Booking.user_id == 1)).all()
    assert [b.session_id for b in bookings] == [second.id]


def test_get_schedule(as_client, db):
    jane = as_client("jane@example.com")
    s = first_future_session(db, "Loose Watercolor Landscapes")
    jane.post("/api/v1/bookings", json={"session_id": s.id})
    r = jane.get("/api/v1/schedule")
    assert r.status_code == 200
    assert any(row["workshop"]["title"] == "Loose Watercolor Landscapes" for row in r.json())


def test_get_booking_by_id(as_client, db):
    jane = as_client("jane@example.com")
    s = first_future_session(db, "Loose Watercolor Landscapes")
    booking_id = jane.post("/api/v1/bookings", json={"session_id": s.id}).json()["id"]
    r = jane.get(f"/api/v1/bookings/{booking_id}")
    assert r.status_code == 200
    assert r.json()["id"] == booking_id


# ---------------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------------

def test_get_me(as_client):
    jane = as_client("jane@example.com")
    r = jane.get("/api/v1/me")
    assert r.status_code == 200
    body = r.json()
    assert body["email"] == "jane@example.com"
    assert body["display_name"] == "Jane Doe"
    assert "profile" in body
    assert body["profile"]["handle"] == handle_for(1)


def test_update_me(as_client):
    jane = as_client("jane@example.com")
    r = jane.put("/api/v1/me", json={
        "display_name": "Jane D.",
        "photo_url": "https://img.example.com/jane.jpg",
        "location": "Noe Valley, SF",
        "bio": "Updated.",
        "interests": ["Ceramics"],
    })
    assert r.status_code == 200
    assert r.json()["display_name"] == "Jane D."


def test_update_me_rejects_http_photo_url(as_client):
    jane = as_client("jane@example.com")
    r = jane.put("/api/v1/me", json={
        "display_name": "Jane",
        "photo_url": "http://img.example.com/j.png",
        "location": "", "bio": "", "interests": [],
    })
    assert r.status_code == 422


# ---------------------------------------------------------------------------
# Avatars
# ---------------------------------------------------------------------------

def test_avatar_endpoint(as_client):
    jane = as_client("jane@example.com")
    r = jane.get(f"/avatar/ab12cd34ef56.svg")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("image/svg+xml")


def test_invalid_avatar_handle(as_client):
    jane = as_client("jane@example.com")
    assert jane.get("/avatar/not-a-handle.svg").status_code == 404
    assert jane.get("/avatar/1.svg").status_code == 404


# ---------------------------------------------------------------------------
# Privacy — identity hidden until acceptance
# ---------------------------------------------------------------------------

def test_neighbors_are_anonymous_before_acceptance(as_client):
    jane = as_client("jane@example.com")
    r = jane.get("/api/v1/pairs")
    assert r.status_code == 200
    for neighbor in r.json()["neighbors"]:
        assert neighbor["profile"]["revealed"] is False
        assert neighbor["profile"]["name"] == ""


def test_after_acceptance_pair_profile_is_revealed(as_client, db):
    jane = as_client("jane@example.com")
    req = db.scalar(select(PairRequest))
    jane.post(f"/api/v1/pair-requests/{req.id}/accept")
    db.expire_all()

    r = jane.get("/api/v1/pairs")
    paired = r.json()["paired"]
    assert len(paired) > 0
    # The partner's profile should now be revealed
    assert paired[0]["profile"]["revealed"] is True
    assert paired[0]["profile"]["name"] != ""


# ---------------------------------------------------------------------------
# Abuse / edge cases
# ---------------------------------------------------------------------------

def test_decline_blocks_future_requests_from_sender(as_client, db):
    jane = as_client("jane@example.com")
    priya = as_client("priya@example.com")
    req = db.scalar(select(PairRequest))
    jane.post(f"/api/v1/pair-requests/{req.id}/decline")

    w = workshop_by_title(db, "Loose Watercolor Landscapes")
    r = priya.post("/api/v1/pair-requests", json={
        "workshop_id": w.id, "handle": handle_for(1), "message": ""
    })
    # Sending "succeeds" from sender's perspective (they can't tell they're blocked)
    assert r.status_code in (201, 422)
    # But no new request in DB for watercolor
    new_req = db.scalar(select(PairRequest).where(PairRequest.workshop_id == w.id))
    assert new_req is None


def test_cannot_book_past_session(as_client, db):
    from datetime import datetime, timedelta
    s = first_future_session(db, "Loose Watercolor Landscapes")
    s.starts_at = datetime.now() - timedelta(hours=1)
    db.commit()
    r = as_client("jane@example.com").post("/api/v1/bookings", json={"session_id": s.id})
    assert r.status_code == 422


def test_cannot_cancel_someone_elses_booking(as_client, db):
    jane = as_client("jane@example.com")
    s = first_future_session(db, "Loose Watercolor Landscapes")
    booking_id = jane.post("/api/v1/bookings", json={"session_id": s.id}).json()["id"]
    r = as_client("maya@example.com").delete(f"/api/v1/bookings/{booking_id}")
    assert r.status_code == 422


def test_neighbor_order_by_handle(as_client, db):
    from backend.privacy import handle_for as hf

    jane = as_client("jane@example.com")
    r = jane.get("/api/v1/pairs")
    handles = [n["profile"]["handle"] for n in r.json()["neighbors"]]
    assert handles == sorted(handles)
