"""One zip with everything kept about a person, stored where only they can fetch it."""

import io
import json
import uuid
import zipfile
from datetime import datetime, timedelta

from app.ports.account import AccountRepo, ExportRow
from app.ports.blob_storage import RENDERS_BUCKET, BlobStorage, StorageError
from app.ports.photos import PHOTOS_BUCKET

EXPORTS_BUCKET = "exports"
PER_DAY = 2
FILE_LIMIT_BYTES = 40 * 1024 * 1024
LINK_TTL_S = 24 * 3600


class TooManyExports(Exception):
    pass


def build_export(repo: AccountRepo, storage: BlobStorage, user_id: str, now: datetime) -> str:
    """The storage path of the new zip."""
    if repo.exports_since(user_id, now - timedelta(days=1)) >= PER_DAY:
        raise TooManyExports
    data = dict(repo.export_data(user_id))
    renders = data.pop("renders", [])
    # Photos first: there is one or two, and the PDFs can be made again.
    wanted = [
        (
            PHOTOS_BUCKET,
            str(row["storage_path"]),
            f"photo/{str(row['storage_path']).split('/')[-1]}",
        )
        for row in data.get("photos", [])
    ] + [
        (
            RENDERS_BUCKET,
            str(row["pdf_path"]),
            f"pdf/{row['session_id']}-{str(row['pdf_path']).rsplit('/', 1)[-1]}",
        )
        for row in renders  # newest first
    ]
    buffer, used, left_out = io.BytesIO(), 0, []
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for bucket, path, name in wanted:
            if not path.startswith(f"{user_id}/") or name in archive.namelist():
                continue
            try:
                body_bytes = storage.get(bucket, path)
            except StorageError:
                left_out.append(name)
                continue
            if used + len(body_bytes) > FILE_LIMIT_BYTES:
                left_out.append(name)
                continue
            used += len(body_bytes)
            archive.writestr(name, body_bytes)
        body = data | {"left_out": left_out}
        archive.writestr("data.json", json.dumps(body, default=str, ensure_ascii=False, indent=2))
    export_id = str(uuid.uuid4())
    path = f"{user_id}/{export_id}/cv-data.zip"
    storage.put(EXPORTS_BUCKET, path, buffer.getvalue(), "application/zip")
    repo.record_export(ExportRow(export_id, user_id, path), now)
    return path
