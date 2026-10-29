"""Backend test configuration.

The backend requires a running auth service to validate JWTs and list users.
In tests we replace the auth service calls with:
  1. A lightweight JWT validator that uses the same secret key (bypasses the network).
  2. An in-process auth-service TestClient whose /auth/users endpoint is intercepted
     via pytest-httpx to avoid real HTTP calls.
"""

import os
import re as _re

os.environ.setdefault("KINDRED_SECRET_KEY", "test-secret-key-for-backend-suite-0123456789")

from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from backend.main import create_app
from backend.models import UserClaims, Workshop, Booking, PairRequest
from backend.privacy import alias_for, handle_for
from backend.seed import seed_workshops, seed_demo_activity

SECRET = os.environ["KINDRED_SECRET_KEY"]
ALGORITHM = "HS256"
DEMO_PASSWORD = "kindred-demo"

# ---------------------------------------------------------------------------
# Demo user registry – mirrors the auth service seed data
# ---------------------------------------------------------------------------
NEIGHBORS = [
    (1, "jane@example.com",  "Jane Doe",    ["Watercolor", "Ceramics"]),
    (2, "maya@example.com",  "Maya Torres", ["Watercolor", "Collage"]),
    (3, "priya@example.com", "Priya Shah",  ["Ceramics", "Watercolor"]),
    (4, "leo@example.com",   "Leo Park",    ["Printmaking", "Ceramics"]),
    (5, "sam@example.com",   "Sam Okafor",  ["Collage", "Printmaking"]),
]

_USER_BY_EMAIL = {
    email: UserClaims(user_id=uid, email=email, display_name=name, photo_url="",
                      location="", bio="", interests=interests)
    for uid, email, name, interests in NEIGHBORS
}
ALL_USERS = list(_USER_BY_EMAIL.values())


def make_access_token(user_id: int, session_version: int = 0) -> str:
    payload = {
        "sub": str(user_id),
        "sv": session_version,
        "type": "access",
        "iat": datetime.now(tz=timezone.utc),
        "exp": datetime.now(tz=timezone.utc) + timedelta(minutes=15),
    }
    return jwt.encode(payload, SECRET, algorithm=ALGORITHM)


def auth_headers(email: str) -> dict[str, str]:
    user = _USER_BY_EMAIL[email]
    return {"Authorization": f"Bearer {make_access_token(user.user_id)}"}


@pytest.fixture
def app(tmp_path, httpx_mock):
    """App fixture with seeded workshops and mocked auth service calls."""
    _app = create_app(f"sqlite:///{tmp_path / 'backend_test.db'}", seed=False)

    # Mock auth service /auth/users — returns our in-process user list
    httpx_mock.add_response(
        method="GET",
        url="http://localhost:8001/auth/users",
        json=[
            {
                "user_id": u.user_id, "email": u.email, "display_name": u.display_name,
                "photo_url": u.photo_url, "location": u.location,
                "bio": u.bio, "interests": u.interests,
            }
            for u in ALL_USERS
        ],
        is_reusable=True, is_optional=True,
    )

    # Mock auth service /auth/verify — decode the token locally
    def verify_handler(request):
        import json
        from httpx import Response as HxResponse
        body = json.loads(request.content)
        try:
            claims = jwt.decode(body["token"], SECRET, algorithms=[ALGORITHM])
            user_id = int(claims["sub"])
            user = next((u for u in ALL_USERS if u.user_id == user_id), None)
            if user is None or claims.get("type") != "access":
                return HxResponse(401, json={"detail": "Invalid token."})
            return HxResponse(200, json={
                "user_id": user.user_id, "email": user.email,
                "display_name": user.display_name, "photo_url": user.photo_url,
                "location": user.location, "bio": user.bio, "interests": user.interests,
                "session_version": claims.get("sv", 0),
            })
        except Exception:
            return HxResponse(401, json={"detail": "Invalid token."})

    httpx_mock.add_callback(
        verify_handler, method="POST", url="http://localhost:8001/auth/verify", is_reusable=True, is_optional=True,
    )

    # Mock auth service /auth/profile/{id} PUT
    def update_profile_handler(request):
        import json
        from httpx import Response as HxResponse
        match = _re.search(r"/auth/profile/(\d+)", str(request.url))
        user_id = int(match.group(1)) if match else None
        user = next((u for u in ALL_USERS if u.user_id == user_id), None)
        if user is None:
            return HxResponse(404, json={"detail": "User not found."})
        body = json.loads(request.content)
        return HxResponse(200, json={
            "user_id": user.user_id, "email": user.email,
            "display_name": body.get("display_name", user.display_name),
            "photo_url": body.get("photo_url", user.photo_url),
            "location": body.get("location", user.location),
            "bio": body.get("bio", user.bio),
            "interests": body.get("interests", user.interests),
        })

    httpx_mock.add_callback(
        update_profile_handler, method="PUT",
        url=_re.compile(r"http://localhost:8001/auth/profile/\d+"), is_reusable=True, is_optional=True,
    )

    with TestClient(_app) as client:
        with _app.state.sessionmaker() as db:
            seed_workshops(db)
            seed_demo_activity(db, {e: u.user_id for e, u in _USER_BY_EMAIL.items()})
        yield _app


@pytest.fixture
def client(app):
    return TestClient(app, follow_redirects=False)


@pytest.fixture
def db(app):
    with app.state.sessionmaker() as session:
        yield session


@pytest.fixture
def as_client(client):
    """Return a helper that makes authenticated requests for a given email."""
    def _make(email: str):
        headers = auth_headers(email)
        class _C:
            def get(self, url, **kw):
                return client.get(url, headers=headers, **kw)
            def post(self, url, **kw):
                return client.post(url, headers=headers, **kw)
            def put(self, url, **kw):
                return client.put(url, headers=headers, **kw)
            def delete(self, url, **kw):
                return client.delete(url, headers=headers, **kw)
        return _C()
    return _make


def workshop_by_title(db, title) -> Workshop:
    return db.scalar(select(Workshop).where(Workshop.title == title))


def first_future_session(db, title):
    w = workshop_by_title(db, title)
    return min((s for s in w.sessions if s.starts_at > datetime.now()), key=lambda s: s.starts_at)
