from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from . import config
from .db import Base, make_engine, make_sessionmaker
from .routers import avatars, bookings, discover, pairs, profile


def _fetch_demo_user_ids() -> dict[str, int]:
    """Fetch email → user_id for seeded demo users from the auth service.

    Returns an empty dict if the auth service is unreachable so seeding can be
    retried later without blocking startup.
    """
    try:
        resp = httpx.get(f"{config.AUTH_SERVICE_URL.rstrip('/')}/auth/users", timeout=3.0)
        if resp.status_code != 200:
            return {}
        return {u["email"]: u["user_id"] for u in resp.json()}
    except httpx.RequestError:
        return {}


def create_app(database_url: str | None = None, seed: bool | None = None) -> FastAPI:
    engine = make_engine(database_url or config.DATABASE_URL)
    sessionmaker = make_sessionmaker(engine)
    should_seed = config.SEED_DEMO if seed is None else seed

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        Base.metadata.create_all(engine)
        if should_seed:
            from .seed import seed_demo_activity, seed_workshops
            with sessionmaker() as db:
                seed_workshops(db)
                # Best-effort: fetch the demo user ids from auth-service and
                # seed the demo pair request + bookings. If auth-service isn't
                # reachable yet (cold-start ordering), skip quietly — a later
                # request will trigger a re-seed attempt.
                user_ids = _fetch_demo_user_ids()
                if user_ids:
                    seed_demo_activity(db, user_ids)
        yield
        engine.dispose()

    app = FastAPI(title="Kindred Backend API", lifespan=lifespan)
    app.state.sessionmaker = sessionmaker

    for module in (discover, pairs, bookings, profile, avatars):
        app.include_router(module.router)

    @app.get("/health", include_in_schema=False)
    def health():
        return {"status": "ok"}

    return app


app = create_app()

# AWS Lambda entry point (API Gateway proxy → ASGI via Mangum).
from mangum import Mangum  # noqa: E402

handler = Mangum(app)
