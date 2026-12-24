"""POST /sessions/{id}/template: re-render a finished CV, charging only the tier difference."""

import threading
import uuid

import pytest

from app.ports.blob_storage import StorageError
from app.services.template_switch import switch_template
from tests.fakes.backend import auth_header, fund, start_headers
from tests.fakes.fake_auth import TOKEN_B, USER_A
from tests.fakes.fake_renderers import FakeCoverLetterRenderer

CV = {"full_name": "Test Person"}


@pytest.fixture
def ready(backend):
    backend.templates.rows += [
        {"id": "designed-one", "tier": "designed", "is_active": True},
        {"id": "premium-one", "tier": "premium", "is_active": True},
        {"id": "retired", "tier": "premium", "is_active": False},
    ]
    backend.master_profiles.upsert_default(USER_A, {"accent_color": "#112233"})
    fund(backend, USER_A, 100)
    return backend


def _session(backend, **cols):
    cols = {
        "status": "succeeded",
        "tailored_cv": CV,
        "paid_tier": "standard",
        "template_id": "classic",
        "jd_domain": "tech",
    } | cols
    return backend.sessions.seed(USER_A, **cols)


def _switch(client, sid, template_id, headers=None):
    return client.post(
        f"/sessions/{sid}/template",
        json={"template_id": template_id},
        headers=headers or start_headers(),
    )


def _charges(backend):
    return [-r["delta_balance"] for r in backend.credits.ledger_rows if r["kind"] == "tier_upgrade"]


# A switch first renders the watermarked preview (to fail before charging); only the clean
# render is the paid one.
def _clean(ready):
    return [c for c in ready.render_service.calls if not c[2].watermark]


def test_an_upgrade_charges_the_difference_and_renders_the_new_template(client, ready):
    sid = _session(ready, cover_letter_text="letter")
    r = _switch(client, sid, "premium-one")
    assert (r.status_code, r.json()) == (
        200,
        {"template_id": "premium-one", "paid_tier": "premium", "charged": 4, "balance": 96},
    )
    assert _charges(ready) == [4]
    assert f"upgrade:{sid}:premium" in ready.credits.by_key
    row = ready.sessions.raw(sid)
    assert (row["template_id"], row["paid_tier"], row["status"]) == (
        "premium-one",
        "premium",
        "succeeded",
    )
    assert ready.renders.rows[row["current_render_id"]]["template_id"] == "premium-one"
    ((user, session, req),) = _clean(ready)
    assert (user, session) == (USER_A, sid)
    assert (req.cv, req.template_id, req.accent, req.locale, req.watermark) == (
        CV,
        "premium-one",
        "#112233",
        "en",
        False,
    )
    assert FakeCoverLetterRenderer.calls == []


@pytest.mark.parametrize(
    ("steps", "charges"),
    [
        (["premium-one", "designed-one", "premium-one"], [4]),
        (["designed-one", "premium-one"], [2, 2]),
        (["premium-one", "classic"], [4]),
    ],
)
def test_only_a_new_highest_tier_is_charged(client, ready, steps, charges):
    sid = _session(ready)
    for template_id in steps:
        r = _switch(client, sid, template_id)
        assert r.status_code == 200, r.text
    assert _charges(ready) == charges
    assert ready.sessions.raw(sid)["paid_tier"] == "premium"
    assert ready.sessions.raw(sid)["template_id"] == steps[-1]
    assert ready.credits.balance(USER_A) == (96, 0)


def test_a_session_with_no_recorded_tier_counts_as_standard(client, ready):
    sid = _session(ready, paid_tier=None)
    assert _switch(client, sid, "classic").json()["paid_tier"] == "standard"
    assert _switch(client, sid, "designed-one").json()["charged"] == 2


def test_a_replayed_key_charges_and_renders_once(client, ready):
    sid = _session(ready)
    headers = start_headers()
    first = _switch(client, sid, "premium-one", headers)
    second = _switch(client, sid, "premium-one", headers)
    assert (second.status_code, second.json()) == (200, first.json())
    assert _charges(ready) == [4]
    assert len(_clean(ready)) == 1
    other = _switch(client, sid, "designed-one", headers)
    assert (other.status_code, other.json()["code"]) == (422, "IDEMPOTENCY_MISMATCH")


def test_the_idempotency_key_is_required(client, ready):
    sid = _session(ready)
    r = _switch(client, sid, "premium-one", auth_header())
    assert (r.status_code, r.json()["code"]) == (400, "IDEMPOTENCY_KEY_REQUIRED")
    assert _charges(ready) == []


def test_a_low_balance_is_refused_and_nothing_changes(client, ready):
    sid = _session(ready)
    ready.credits.balances[USER_A] = (5, 2)
    r = _switch(client, sid, "premium-one")
    body = r.json()
    assert (r.status_code, body["code"]) == (402, "INSUFFICIENT_CREDITS")
    assert (body["credits_required"], body["credits_available"]) == (4, 3)
    assert _charges(ready) == []
    assert ready.sessions.raw(sid)["paid_tier"] == "standard"
    assert ready.sessions.raw(sid)["template_id"] == "classic"
    assert _clean(ready) == []


@pytest.mark.parametrize(
    "status", ["running", "awaiting_input", "failed", "cancelled", "ineligible", "expired"]
)
def test_only_a_succeeded_session_can_switch(client, ready, status):
    """A failed run keeps its tailored CV but was refunded: it must not be re-rendered."""
    sid = _session(ready, status=status)
    r = _switch(client, sid, "classic")
    assert (r.status_code, r.json()["code"]) == (409, "SESSION_NOT_FINISHED")
    assert _charges(ready) == []
    assert _clean(ready) == []


def test_a_session_without_a_stored_cv_cannot_be_re_rendered(client, ready):
    sid = _session(ready, tailored_cv=None)
    r = _switch(client, sid, "premium-one")
    assert (r.status_code, r.json()["code"]) == (409, "RERENDER_UNAVAILABLE")
    assert _charges(ready) == []


@pytest.mark.parametrize("template_id", ["nope", "retired"])
def test_an_unknown_or_inactive_template_is_refused(client, ready, template_id):
    sid = _session(ready)
    r = _switch(client, sid, template_id)
    assert (r.status_code, r.json()["code"]) == (422, "TEMPLATE_UNKNOWN")
    assert _charges(ready) == []


def test_another_users_session_is_not_found(client, ready):
    sid = _session(ready)
    assert _switch(client, sid, "premium-one", start_headers(TOKEN_B)).status_code == 404
    assert _switch(client, str(uuid.uuid4()), "premium-one").status_code == 404
    assert client.post(f"/sessions/{sid}/template", json={"template_id": "x"}).status_code == 401
    assert _charges(ready) == []


@pytest.mark.parametrize("broken", [RuntimeError("boom"), StorageError("put failed")])
def test_a_failed_render_is_retried_without_a_second_charge(client, ready, broken):
    sid = _session(ready)
    headers = start_headers()
    ready.render_service.fail_clean = broken  # the preview worked; the paid render did not
    r = _switch(client, sid, "premium-one", headers)
    assert (r.status_code, r.json()["code"]) == (502, "RENDER_FAILED")
    row = ready.sessions.raw(sid)
    assert (row["paid_tier"], row["template_id"]) == ("premium", "classic")
    assert row.get("current_render_id") is None

    ready.render_service.fail_clean = None
    retry = _switch(client, sid, "premium-one", headers)
    assert (retry.status_code, retry.json()["charged"]) == (200, 0)
    assert _charges(ready) == [4]
    assert ready.sessions.raw(sid)["template_id"] == "premium-one"


def test_a_template_that_cannot_render_this_cv_is_never_charged(client, ready):
    sid = _session(ready)
    ready.render_service.fail["premium-one"] = RuntimeError("boom")
    r = _switch(client, sid, "premium-one")
    assert (r.status_code, r.json()["code"]) == (502, "RENDER_FAILED")
    assert _charges(ready) == [] and ready.credits.balance(USER_A) == (100, 0)
    assert ready.sessions.raw(sid)["paid_tier"] == "standard"


def test_a_ledger_key_used_for_something_else_is_a_conflict(client, ready):
    sid = _session(ready)
    ready.credits.grant(USER_A, 1, "adjustment", f"upgrade:{sid}:premium")
    r = _switch(client, sid, "premium-one")
    assert (r.status_code, r.json()["code"]) == (409, "CREDITS_CONFLICT")
    assert ready.sessions.raw(sid)["paid_tier"] == "standard"


@pytest.mark.parametrize("attempt", range(3))
def test_concurrent_upgrades_charge_only_up_to_the_highest_tier(client, ready, attempt):
    """Both requests reach the charge together unless upgrades of a session are serialised."""
    sid = _session(ready)
    together = threading.Barrier(2)
    charge = ready.credit_ops.tier_upgrade

    def meet_then_charge(*args):
        try:
            together.wait(timeout=0.3)
        except threading.BrokenBarrierError:
            pass  # serialised: the other request has not reached the charge
        return charge(*args)

    ready.credit_ops.tier_upgrade = meet_then_charge
    container = client.app.state.container
    errors: list[BaseException] = []

    def switch(template_id):
        try:
            switch_template(container, USER_A, sid, template_id)
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=switch, args=(t,)) for t in ("designed-one", "premium-one")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)
    assert errors == []
    assert sum(_charges(ready)) == 4
    assert ready.credits.balance(USER_A) == (96, 0)
    assert ready.sessions.raw(sid)["paid_tier"] == "premium"


def test_a_cv_too_long_to_render_is_refused_before_any_charge(client, ready):
    from app.rendering.overflow import RenderTooLong

    sid = _session(ready)
    ready.render_service.error = RenderTooLong(7)
    r = _switch(client, sid, "premium-one")
    assert (r.status_code, r.json()["code"]) == (422, "RENDER_TOO_LONG")
    assert _charges(ready) == []
    assert ready.sessions.raw(sid)["paid_tier"] == "standard"
