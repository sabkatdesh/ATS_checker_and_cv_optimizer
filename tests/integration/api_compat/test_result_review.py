"""GET /sessions/{id}/result and PATCH /sessions/{id}/review."""

from tests.fakes.backend import auth_header
from tests.fakes.fake_auth import TOKEN_B
from tests.integration.api_compat.review_world import (
    FLAGGED,
    ORIGINAL,
    line_of,
    patch,
    result,
    seed_finished,
)


def test_result_shows_changes_claims_and_score(client, backend):
    body = result(client, seed_finished(backend))
    line = line_of(body, FLAGGED)
    assert (line["state"], line["before"], line["text"]) == ("changed", ORIGINAL, FLAGGED)
    [claim] = body["trust"]["claims"]
    assert (claim["state"], claim["line_id"]) == ("open", line["id"])
    assert (body["trust"]["open_hard"], body["can_download"], body["rev"]) == (1, False, 0)
    assert body["counts"]["changed"] >= 1 and body["title"] == "Engineer"
    assert body["score"]["applies"] is True and body["letter"] is None


def test_rejecting_the_line_saves_the_original_and_unlocks(client, backend):
    sid = seed_finished(backend, current_render_id=None)
    line = line_of(result(client, sid), FLAGGED)
    reply = patch(client, sid, 0, lines={line["id"]: {"decision": "rejected"}})
    body = reply.json()
    assert reply.status_code == 200, reply.text
    assert (body["rev"], body["can_download"]) == (1, True)
    assert line_of(body, FLAGGED)["text"] == ORIGINAL
    row = backend.sessions.raw(sid)
    assert row["tailored_cv"]["work_experience"][0]["responsibilities"][0] == ORIGINAL
    assert row["ai_cv"]["work_experience"][0]["responsibilities"][0] == FLAGGED
    assert (row["open_claims"], row["review_rev"]) == (0, 1)


def test_undo_brings_the_change_back(client, backend):
    sid = seed_finished(backend)
    line = line_of(result(client, sid), FLAGGED)
    patch(client, sid, 0, lines={line["id"]: {"decision": "rejected"}})
    body = patch(client, sid, 1, lines={line["id"]: None}).json()
    assert line_of(body, FLAGGED)["text"] == FLAGGED and body["trust"]["open_hard"] == 1


def test_removing_a_claim_rejects_its_line_and_undoing_the_line_reopens_it(client, backend):
    sid = seed_finished(backend)
    body = result(client, sid)
    claim = body["trust"]["claims"][0]
    body = patch(client, sid, 0, claims={claim["id"]: "removed"}).json()
    assert body["trust"]["claims"][0]["state"] == "removed" and body["can_download"]
    body = patch(client, sid, 1, lines={claim["line_id"]: None}).json()
    assert body["trust"]["claims"][0]["state"] == "open" and not body["can_download"]


def test_keeping_a_claim_unlocks(client, backend):
    sid = seed_finished(backend)
    claim = result(client, sid)["trust"]["claims"][0]
    body = patch(client, sid, 0, claims={claim["id"]: "kept"}).json()
    assert body["can_download"] and line_of(body, FLAGGED)["text"] == FLAGGED


def test_stale_rev_is_409_and_changes_nothing(client, backend):
    sid = seed_finished(backend)
    line = line_of(result(client, sid), FLAGGED)
    patch(client, sid, 0, lines={line["id"]: {"decision": "rejected"}})
    before = dict(backend.sessions.raw(sid))
    reply = patch(client, sid, 0, lines={line["id"]: {"decision": "removed"}})
    assert (reply.status_code, reply.json()["code"], reply.json()["rev"]) == (
        409,
        "REVIEW_CONFLICT",
        1,
    )
    assert backend.sessions.raw(sid) == before


def test_a_save_that_loses_the_race_is_409(client, backend, monkeypatch):
    sid = seed_finished(backend)
    line = line_of(result(client, sid), FLAGGED)
    monkeypatch.setattr(backend.sessions, "update_if_rev", lambda *a, **k: False)
    reply = patch(client, sid, 0, lines={line["id"]: {"decision": "rejected"}})
    assert reply.json()["code"] == "REVIEW_CONFLICT"


def test_bad_ids_and_text_are_refused(client, backend):
    sid = seed_finished(backend)
    line = line_of(result(client, sid), FLAGGED)
    for changes, code in (
        ({"lines": {"nope": {"decision": "rejected"}}}, "LINE_UNKNOWN"),
        ({"claims": {"nope": "kept"}}, "CLAIM_UNKNOWN"),
        ({"lines": {line["id"]: {"decision": "edited", "text": " <b></b> "}}}, "TEXT_INVALID"),
        ({"lines": {line["id"]: {"decision": "edited", "text": "x" * 2001}}}, "TEXT_INVALID"),
        ({"lines": {line["id"]: {"decision": "edited"}}}, "TEXT_INVALID"),
    ):
        reply = patch(client, sid, 0, **changes)
        assert (reply.status_code, reply.json()["code"]) == (422, code), changes
    assert backend.sessions.raw(sid).get("review_rev", 0) == 0


def test_edited_text_is_cleaned(client, backend):
    sid = seed_finished(backend)
    line = line_of(result(client, sid), FLAGGED)
    edit = {"decision": "edited", "text": "  <i>Ran</i> the\u200b service  "}
    body = patch(client, sid, 0, lines={line["id"]: edit}).json()
    assert line_of(body, FLAGGED)["text"] == "Ran the service"


def test_review_never_touches_the_ledger_or_logs_the_text(client, backend, capsys, caplog):
    sid = seed_finished(backend)
    line = line_of(result(client, sid), FLAGGED)
    before = list(backend.credits.ledger_rows)
    secret = "Zanzibar confidential figure"
    patch(client, sid, 0, lines={line["id"]: {"decision": "edited", "text": secret}})
    out = capsys.readouterr()
    assert backend.credits.ledger_rows == before
    assert secret not in caplog.text + out.out + out.err


def test_another_users_session_is_404(client, backend):
    sid = seed_finished(backend)
    headers = auth_header(TOKEN_B)
    for reply in (
        client.get(f"/sessions/{sid}/result", headers=headers),
        client.patch(f"/sessions/{sid}/review", json={"rev": 0}, headers=headers),
        client.get(f"/sessions/{sid}/download?kind=cv", headers=headers),
    ):
        assert (reply.status_code, reply.json()["code"]) == (404, "SESSION_NOT_FOUND")


def test_unfinished_session_is_409(client, backend):
    sid = seed_finished(backend, status="running")
    reply = client.get(f"/sessions/{sid}/result", headers=auth_header())
    assert (reply.status_code, reply.json()["code"]) == (409, "SESSION_NOT_FINISHED")


def test_an_old_session_reads_without_claims(client, backend):
    sid = seed_finished(backend, ai_cv=None, evidence=None, pipeline_summary=None, open_claims=0)
    body = result(client, sid)
    assert body["trust"]["claims"] == [] and body["can_download"]
    assert line_of(body, FLAGGED)["state"] == "unchanged"
    edit = {"decision": "edited", "text": "Cut costs a lot"}
    saved = patch(client, sid, 0, lines={line_of(body, FLAGGED)["id"]: edit}).json()
    assert line_of(saved, FLAGGED)["text"] == "Cut costs a lot"
    assert backend.sessions.raw(sid)["ai_cv"] is not None
