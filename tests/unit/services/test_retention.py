from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.adapters.db.account_repo import MemoryAccountRepo
from app.ports.account import ExportRow
from app.services import retention
from app.services.retention import RetentionDeps, run_retention

NOW = datetime(2026, 12, 31, 21, 0, tzinfo=UTC)
MB = 1024 * 1024


@dataclass
class Repo:
    renders: list[dict[str, Any]] = field(default_factory=list)
    calls: dict[str, Any] = field(default_factory=dict)
    database: int = 10 * MB
    files: int = 10 * MB

    def stale_free_renders(self, inactive_since: datetime, limit: int) -> list[dict[str, Any]]:
        self.calls["renders_before"] = inactive_since
        return self.renders

    def delete_render(self, render_id: str) -> None:
        self.calls.setdefault("deleted", []).append(render_id)

    def delete_llm_calls(self, before: datetime) -> int:
        self.calls["llm_before"] = before
        return 3

    def delete_signup_guards(self, before: datetime) -> int:
        self.calls["guards_before"] = before
        return 1

    def database_bytes(self) -> int:
        return self.database

    def storage_bytes(self) -> int:
        return self.files


class Storage:
    def __init__(self, fail: bool = False) -> None:
        self.fail, self.deleted = fail, []  # type: ignore[var-annotated]

    def delete(self, bucket: str, paths: list[str]) -> None:
        if self.fail:
            raise RuntimeError("u/s/cv.pdf")
        self.deleted += paths


def deps(repo: Repo, storage: Storage | None = None, **changes: Any) -> RetentionDeps:
    values: dict[str, Any] = {
        "repo": repo,
        "storage": storage or Storage(),
        "accounts": MemoryAccountRepo(),
        "purge_idempotency": lambda hours: 2,
        "check_ledger": lambda: 0,
        "db_limit_mb": 100,
        "storage_limit_mb": 100,
    }
    return RetentionDeps(**(values | changes))


@pytest.fixture
def alerts(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []
    monkeypatch.setattr(retention, "alert", lambda name, **_: seen.append(name))
    monkeypatch.setattr(retention, "alert_warning", lambda name, **_: seen.append(name))
    return seen


ROW = {
    "id": "r1",
    "pdf_path": "u/s/cv.pdf",
    "thumbnail_path": "u/s/t.webp",
    "pages": ["u/s/1.webp"],
}


def test_periods_are_the_promised_ones(alerts: list[str]) -> None:
    repo, hours = Repo(), []
    run_retention(deps(repo, purge_idempotency=lambda h: hours.append(h) or 0), NOW)
    assert repo.calls["renders_before"] == NOW - timedelta(days=180)
    assert repo.calls["llm_before"] == datetime(2025, 11, 30, 21, 0, tzinfo=UTC)  # 13 months
    assert repo.calls["guards_before"] == NOW - timedelta(days=30)
    assert hours == [24]
    assert alerts == []


def test_old_free_files_are_deleted_before_their_row(alerts: list[str]) -> None:
    repo, storage = Repo(renders=[ROW]), Storage()
    report = run_retention(deps(repo, storage), NOW)
    assert storage.deleted == ["u/s/cv.pdf", "u/s/t.webp", "u/s/1.webp"]
    assert repo.calls["deleted"] == ["r1"]
    assert report.failed == []


def test_a_file_that_cannot_be_deleted_keeps_its_row_and_other_rules_still_run(
    alerts: list[str],
) -> None:
    repo = Repo(renders=[ROW])
    report = run_retention(deps(repo, Storage(fail=True)), NOW)
    assert "deleted" not in repo.calls
    assert report.failed == ["old_pdfs"]
    assert "guards_before" in repo.calls
    assert alerts == ["maintenance.failed"]


@pytest.mark.parametrize(
    ("used", "expected"), [(69, []), (70, ["limits.database_70"]), (85, ["limits.database_85"])]
)
def test_size_warnings(used: int, expected: list[str], alerts: list[str]) -> None:
    run_retention(deps(Repo(database=used * MB)), NOW)
    assert alerts == expected


def test_a_ledger_difference_is_reported_by_the_check_itself(alerts: list[str]) -> None:
    report = run_retention(deps(Repo(), check_ledger=lambda: 1), NOW)
    assert report.ledger_ok is False


def test_exports_are_kept_for_a_day(alerts: list[str]) -> None:
    accounts, storage = MemoryAccountRepo(), Storage()
    accounts.record_export(ExportRow("old", "u", "u/old/cv-data.zip"), NOW - timedelta(hours=25))
    accounts.record_export(ExportRow("new", "u", "u/new/cv-data.zip"), NOW - timedelta(hours=23))
    run_retention(deps(Repo(), storage, accounts=accounts), NOW)
    assert storage.deleted == ["u/old/cv-data.zip"]
    assert [e.id for e, _ in accounts.exports] == ["new"]
