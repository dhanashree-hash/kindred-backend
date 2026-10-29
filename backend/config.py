import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

ENV = os.getenv("KINDRED_ENV", "development")
DATABASE_URL = os.getenv("BACKEND_DATABASE_URL", f"sqlite:///{BASE_DIR / 'backend.db'}")
SEED_DEMO = os.getenv("KINDRED_SEED_DEMO", "1" if ENV != "production" else "0") == "1"

# URL of the auth service — used to verify tokens on each request.
AUTH_SERVICE_URL = os.getenv("AUTH_SERVICE_URL", "http://localhost:8001")

MAX_PENDING_REQUESTS = 10
