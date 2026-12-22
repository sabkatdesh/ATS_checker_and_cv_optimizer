"""What the live fixtures and scripts/load_smoke_jobs.py share: signing in, and one opened and
cleaned-up session on the dev database."""

import json
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

import httpx

from app.adapters.db.master_profile_repo import PgMasterProfileRepo
from app.adapters.storage.supabase_client import make_supabase_client
from app.adapters.storage.supabase_storage import SupabaseBlobStorage
from tests.live._db import LiveDb, OneConnection, admin_connection
from tests.live._env import LIVE_DIR, LiveEnv, load_live_env
from tests.remote._auth_admin import (
    TIMEOUT_S,
    get_user_request,
    magiclink_request,
    verify_request,
)

PROFILE = LIVE_DIR.parent / "fixtures" / "profiles" / "jane_example.json"


def sign_in(live: LiveEnv, user_id: str) -> str:
    """An access token from the project's own Auth. The admin magic link sends no email and
    leaves the user's password alone."""
    base = live.remote.base_url
    secret = live.remote.secret_key.get_secret_value()
    publishable = live.remote.publishable_key.get_secret_value()

    def send(request: httpx.Request, what: str) -> dict[str, Any]:
        response = http.send(request)
        assert response.status_code == 200, f"{what}: HTTP {response.status_code}"
        return dict(response.json())

    with httpx.Client(timeout=TIMEOUT_S) as http:
        email = send(get_user_request(base, secret, user_id), "user")["email"]
        link = send(magiclink_request(base, secret, email), "link")
        hashed = link.get("hashed_token") or link["properties"]["hashed_token"]
        return str(send(verify_request(base, publishable, hashed), "verify")["access_token"])


@contextmanager
def opened(live: LiveEnv) -> Iterator[LiveDb]:
    """The database helper, with a profile for both users; everything made meanwhile is deleted
    at the end, whatever happened."""
    storage = SupabaseBlobStorage(
        make_supabase_client(live.remote.base_url, live.remote.secret_key)
    )
    with admin_connection(live) as admin:
        db = LiveDb(live, admin, storage)
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        try:
            for user_id in live.users:
                db.give_profile(
                    user_id, profile, PgMasterProfileRepo(OneConnection(admin)).upsert_default
                )
            yield db
        finally:
            db.clean()
            db.clean_profiles()


@dataclass(frozen=True)
class LiveSession:
    live: LiveEnv
    db: LiveDb
    token: Callable[[str], str]


@contextmanager
def live_session() -> Iterator[LiveSession]:
    live = load_live_env()
    with opened(live) as db:
        yield LiveSession(live, db, lambda user_id: sign_in(live, user_id))
