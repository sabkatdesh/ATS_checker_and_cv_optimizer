"""A start refused for credits shows the balance, read in a thread and not on the event loop."""

import asyncio

from app.services.credits import CreditsService
from tests.fakes.backend import fund, start_headers
from tests.fakes.fake_auth import USER_A
from tests.integration.api_compat.test_priced_start import JD, PROFILE


def test_the_402_balance_is_read_off_the_event_loop(client, backend, monkeypatch):
    backend.master_profiles.upsert_default(USER_A, dict(PROFILE))
    fund(backend, USER_A, 5)
    on_loop: list[bool] = []
    real = CreditsService.available

    def available(self, user_id: str) -> int:
        try:
            asyncio.get_running_loop()
            on_loop.append(True)
        except RuntimeError:
            on_loop.append(False)
        return real(self, user_id)

    monkeypatch.setattr(CreditsService, "available", available)
    r = client.post("/sessions/start", json={"job_description": JD}, headers=start_headers())
    assert (r.status_code, r.json()["credits_available"]) == (402, 5)
    assert on_loop and not any(on_loop)
