"""Privacy lens: controls what one user may know about another.

The backend never returns raw user_ids or emails in public-facing list endpoints.
Instead it returns Profile objects via PrivacyLens.view(), which carries only the
alias and avatar handle before acceptance, and additionally the display name and
photo after acceptance.
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.orm import Session as DbSession

from . import config
from .models import PairRequest, RequestStatus, UserClaims

# The secret key is shared between auth-service and backend so that alias
# derivation is consistent.  Both services read KINDRED_SECRET_KEY.
import os as _os

_secret = _os.getenv("KINDRED_SECRET_KEY", "")
_ALIAS_KEY = hmac.new(_secret.encode(), b"kindred/alias/v1", hashlib.sha256).digest() if _secret else b"\x00" * 32

ADJECTIVES = (
    "Amber", "Azure", "Birch", "Bronze", "Cedar", "Cobalt", "Coral", "Crimson", "Dusky", "Ember",
    "Fern", "Golden", "Hazel", "Indigo", "Ivory", "Jade", "Juniper", "Lilac", "Linen", "Maple",
    "Marble", "Mellow", "Misty", "Moss", "Navy", "Olive", "Opal", "Pearl", "Plum", "Quiet",
    "Rosy", "Russet", "Saffron", "Sage", "Sandy", "Scarlet", "Silver", "Slate", "Sunny", "Teal",
    "Tawny", "Umber", "Velvet", "Violet", "Willow", "Windy", "Wild", "Zinc",
)
NOUNS = (
    "Badger", "Crane", "Dove", "Egret", "Finch", "Fox", "Gecko", "Heron", "Ibis", "Jay",
    "Kestrel", "Lark", "Lynx", "Marten", "Newt", "Otter", "Owl", "Pika", "Quail", "Robin",
    "Sparrow", "Stoat", "Swift", "Tern", "Thrush", "Vole", "Wren", "Yak", "Hare", "Mole",
    "Seal", "Stork", "Swan", "Toad", "Wasp", "Bison", "Civet", "Dingo", "Eland", "Ferret",
    "Gull", "Hornet", "Ibex", "Koala", "Lemur", "Moth", "Oriole", "Puffin",
)


def _reload_alias_key() -> bytes:
    """Re-derive the key from the current env var (used in tests where the var
    is set after import time)."""
    secret = _os.getenv("KINDRED_SECRET_KEY", "")
    return hmac.new(secret.encode(), b"kindred/alias/v1", hashlib.sha256).digest() if secret else b"\x00" * 32


def _digest(user_id: int) -> bytes:
    key = _reload_alias_key()
    return hmac.new(key, str(user_id).encode(), hashlib.sha256).digest()


def alias_for(user_id: int) -> str:
    d = _digest(user_id)
    return f"{ADJECTIVES[d[0] % len(ADJECTIVES)]} {NOUNS[d[1] % len(NOUNS)]}"


def handle_for(user_id: int) -> str:
    """Opaque, stable, non-reversible public id. Also seeds the identicon avatar."""
    return _digest(user_id)[2:8].hex()


PALETTE = ("#6E56CF", "#D9572A", "#2F8A50", "#3570BF", "#C93D6E", "#B7791F", "#1F8A9E")


def color_for(handle: str) -> str:
    return PALETTE[int(handle[4:6], 16) % len(PALETTE)]


@dataclass(frozen=True)
class Profile:
    handle: str
    alias: str
    revealed: bool = False
    name: str = ""
    photo_url: str = ""

    @property
    def avatar_url(self) -> str:
        return f"/avatar/{self.handle}.svg"

    @property
    def color(self) -> str:
        return color_for(self.handle)

    @property
    def label(self) -> str:
        return self.name if self.revealed else self.alias

    @property
    def first_name(self) -> str:
        return self.name.split()[0] if self.revealed and self.name else self.alias

    @property
    def initials(self) -> str:
        parts = (self.name if self.revealed else self.alias).split()
        return "".join(p[0] for p in parts[:2]).upper()


class PrivacyLens:
    """Per-request view of other users from viewer_id's point of view."""

    def __init__(self, db: DbSession, viewer_id: int):
        self.db = db
        self.viewer_id = viewer_id
        self._revealed: set[int] | None = None

    @property
    def revealed_ids(self) -> set[int]:
        if self._revealed is None:
            rows = self.db.execute(
                select(PairRequest.from_user_id, PairRequest.to_user_id).where(
                    PairRequest.status == RequestStatus.ACCEPTED,
                    or_(
                        PairRequest.from_user_id == self.viewer_id,
                        PairRequest.to_user_id == self.viewer_id,
                    ),
                )
            ).all()
            self._revealed = {a if b == self.viewer_id else b for a, b in rows}
        return self._revealed

    def forget(self) -> None:
        self._revealed = None

    def can_see_identity(self, user_id: int) -> bool:
        return user_id == self.viewer_id or user_id in self.revealed_ids

    def view(self, user: UserClaims) -> Profile:
        base = dict(handle=handle_for(user.id), alias=alias_for(user.id))
        if self.can_see_identity(user.id):
            return Profile(**base, revealed=True, name=user.display_name, photo_url=user.photo_url or "")
        return Profile(**base)
