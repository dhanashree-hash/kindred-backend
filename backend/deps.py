from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.orm import Session as DbSession

from .auth_client import get_current_user
from .models import UserClaims
from .privacy import PrivacyLens

MAX_ID = 2**62


def parse_id(value: str) -> int | None:
    return int(value) if value.isascii() and value.isdigit() and len(value) <= 18 else None


def get_db(request: Request) -> Iterator[DbSession]:
    db = request.app.state.sessionmaker()
    try:
        yield db
    finally:
        db.close()


Db = Annotated[DbSession, Depends(get_db)]
CurrentUser = Annotated[UserClaims, Depends(get_current_user)]


def get_lens(user: CurrentUser, db: Db) -> PrivacyLens:
    return PrivacyLens(db, user.id)


Lens = Annotated[PrivacyLens, Depends(get_lens)]
