import io
import json
import zipfile
from datetime import UTC, datetime, timedelta

import pytest

from app.adapters.db.account_repo import MemoryAccountRepo
from app.services import account_export
from app.services.account_export import TooManyExports, build_export
from tests.fakes.fake_blob_storage import FakeBlobStorage

NOW = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
USER = "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a01"
SESSION = "0190a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a02"


def world() -> tuple[MemoryAccountRepo, FakeBlobStorage]:
    repo, storage = MemoryAccountRepo(), FakeBlobStorage()
    renders = []
    for name, size in (("cv", 40), ("cover_letter", 40)):
        path = f"{USER}/{SESSION}/{name}.pdf"
        storage.put("renders", path, b"%PDF" + b"x" * size, "application/pdf")
        renders.append({"session_id": SESSION, "pdf_path": path, "created_at": NOW})
    repo.data[USER] = {"profile": [{"display_name": "Synthetic", "created_at": NOW}]}
    repo.data[USER]["renders"] = renders
    return repo, storage


def read(storage: FakeBlobStorage, path: str) -> zipfile.ZipFile:
    return zipfile.ZipFile(io.BytesIO(storage.get("exports", path)))


def test_the_zip_holds_the_data_and_the_pdfs() -> None:
    repo, storage = world()
    path = build_export(repo, storage, USER, NOW)
    assert path.startswith(f"{USER}/")
    names = set(read(storage, path).namelist())
    assert {"data.json", f"pdf/{SESSION}-cv.pdf", f"pdf/{SESSION}-cover_letter.pdf"} <= names
    data = json.loads(read(storage, path).read("data.json"))
    assert data["profile"][0]["display_name"] == "Synthetic"
    assert "renders" not in data


def test_pdfs_past_the_size_limit_are_listed_not_added(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(account_export, "FILE_LIMIT_BYTES", 50)
    repo, storage = world()
    archive = read(storage, build_export(repo, storage, USER, NOW))
    left_out = json.loads(archive.read("data.json"))["left_out"]
    assert left_out == [f"pdf/{SESSION}-cover_letter.pdf"]


def test_two_exports_a_day() -> None:
    repo, storage = world()
    build_export(repo, storage, USER, NOW)
    build_export(repo, storage, USER, NOW)
    with pytest.raises(TooManyExports):
        build_export(repo, storage, USER, NOW)
    build_export(repo, storage, USER, NOW + timedelta(days=1, seconds=1))
