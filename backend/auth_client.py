"""HTTP client for calling the auth service.

The backend calls auth-service on every protected request to validate
the JWT and retrieve up-to-date user claims (enabling session revocation
to take effect within one access-token TTL).
"""

from __future__ import annotations

import httpx
from fastapi import HTTPException, Security
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from . import config
from .logging_setup import log
from .models import UserClaims

_bearer = HTTPBearer(auto_error=True)


def _auth_url(path: str) -> str:
    return f"{config.AUTH_SERVICE_URL.rstrip('/')}{path}"


def verify_token(token: str) -> UserClaims:
    """Call auth-service /auth/verify; raise 401 on any failure."""
    try:
        resp = httpx.post(_auth_url("/auth/verify"), json={"token": token}, timeout=5.0)
    except httpx.RequestError as exc:
        log.error("auth.verify.unreachable error=%r", exc)
        raise HTTPException(status_code=503, detail="Auth service unavailable.") from exc

    if resp.status_code != 200:
        log.warning("auth.verify.rejected status=%d", resp.status_code)
        raise HTTPException(status_code=401, detail="Invalid or expired token.")

    data = resp.json()
    return UserClaims(
        user_id=data["user_id"],
        email=data["email"],
        display_name=data["display_name"],
        photo_url=data.get("photo_url", ""),
        location=data.get("location", ""),
        bio=data.get("bio", ""),
        interests=data.get("interests", []),
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Security(_bearer),
) -> UserClaims:
    return verify_token(credentials.credentials)
