from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException

from ..auth_client import _auth_url
from ..deps import CurrentUser, Db, Lens
from ..logging_setup import log
from ..privacy import handle_for
from ..schemas import MeOut, ProfileOut, ProfileUpdateIn
from ..services import catalog

import httpx

router = APIRouter(prefix="/api/v1")


def _profile_out(p) -> ProfileOut:
    return ProfileOut(
        handle=p.handle, alias=p.alias, revealed=p.revealed,
        name=p.name, photo_url=p.photo_url, avatar_url=p.avatar_url,
        color=p.color, label=p.label, initials=p.initials,
    )


def _valid_photo(url: str) -> bool:
    if not url:
        return True
    parsed = urlparse(url)
    return parsed.scheme == "https" and bool(parsed.netloc) and len(url) <= 500


@router.get("/me", response_model=MeOut)
def get_me(user: CurrentUser, lens: Lens):
    return MeOut(
        user_id=user.user_id,
        email=user.email,
        display_name=user.display_name,
        photo_url=user.photo_url,
        location=user.location,
        bio=user.bio,
        interests=user.interests,
        profile=_profile_out(lens.view(user)),
    )


@router.put("/me", response_model=MeOut)
def update_me(body: ProfileUpdateIn, user: CurrentUser, db: Db, lens: Lens):
    if not _valid_photo(body.photo_url):
        raise HTTPException(status_code=422, detail="photo_url must be an https:// link.")

    mediums = catalog.mediums(db)
    valid_interests = [i for i in body.interests if i in mediums]

    try:
        resp = httpx.put(
            _auth_url(f"/auth/profile/{user.user_id}"),
            json={
                "display_name": body.display_name,
                "photo_url": body.photo_url,
                "location": body.location,
                "bio": body.bio,
                "interests": valid_interests,
            },
            timeout=5.0,
        )
    except httpx.RequestError as exc:
        log.error("auth.update_profile.unreachable user_id=%s error=%r", user.user_id, exc)
        raise HTTPException(status_code=503, detail="Auth service unavailable.") from exc

    if resp.status_code != 200:
        log.warning("auth.update_profile.failed user_id=%s status=%d", user.user_id, resp.status_code)
        raise HTTPException(status_code=resp.status_code, detail=resp.json().get("detail", "Update failed."))

    data = resp.json()
    from ..models import UserClaims
    updated_user = UserClaims(
        user_id=data["user_id"], email=data["email"], display_name=data["display_name"],
        photo_url=data.get("photo_url", ""), location=data.get("location", ""),
        bio=data.get("bio", ""), interests=data.get("interests", []),
    )
    return MeOut(
        user_id=updated_user.user_id,
        email=updated_user.email,
        display_name=updated_user.display_name,
        photo_url=updated_user.photo_url,
        location=updated_user.location,
        bio=updated_user.bio,
        interests=updated_user.interests,
        profile=_profile_out(lens.view(updated_user)),
    )


@router.get("/mediums", response_model=list[str], include_in_schema=False)
def mediums_alias(db: Db, user: CurrentUser):
    return catalog.mediums(db)
