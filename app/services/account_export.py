"""One zip with everything kept about a person, stored where only they can fetch it."""

import io
import json
import uuid
import zipfile
from datetime import datetime, timedelta

from app.ports.account import AccountRepo, ExportRow
from app.ports.blob_storage import RENDERS_BUCKET, BlobStorage, StorageError

EXPORTS_BUCKET = "exports"
PER_DAY = 2
PDF_LIMIT_BYTES = 40 * 1024 * 1024
LINK_TTL_S = 24 * 3600


class TooManyExports(Exception):
    pass


def build_export(repo: AccountRepo, storage: BlobStorage, user_id: str, now: datetime) -> str:
    """The storage path of the new zip."""
    if repo.exports_since(user_id, now - timedelta(days=1)) >= PER_DAY:
        raise TooManyExports
    data = dict(repo.export_data(user_id))
    renders = data.pop("renders", [])
    buffer, used, left_out = io.BytesIO(), 0, []
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for row in renders:  # newest first
            path = str(row["pdf_path"])
            if not path.startswith(f"{user_id}/"):
                continue
            name = f"pdf/{row['session_id']}-{path.rsplit('/', 1)[-1]}"
            if name in archive.namelist():
                continue
            try:
                pdf = storage.get(RENDERS_BUCKET, path)
            except StorageError:
                left_out.append(name)
                continue
            if used + len(pdf) > PDF_LIMIT_BYTES:
                left_out.append(name)
                continue
            used += len(pdf)
            archive.writestr(name, pdf)
        body = data | {"left_out": left_out}
        archive.writestr("data.json", json.dumps(body, default=str, ensure_ascii=False, indent=2))
    export_id = str(uuid.uuid4())
    path = f"{user_id}/{export_id}/cv-data.zip"
    storage.put(EXPORTS_BUCKET, path, buffer.getvalue(), "application/zip")
    repo.record_export(ExportRow(export_id, user_id, path), now)
    return path
