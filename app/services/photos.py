"""Upload, read and remove the user's profile photo."""

from dataclasses import dataclass

import structlog

from app.domain.common import uuid7
from app.ports.blob_storage import BlobStorage, StorageError, signed_url_for_user
from app.ports.photos import PHOTOS_BUCKET, PhotoRepo, photo_path
from app.ports.repositories import JsonDict
from app.rendering.photo import CropBox, photo_data_uri, process_photo
from app.rendering.render_service import PhotoPayload

_log = structlog.get_logger("photos")


@dataclass(frozen=True)
class PhotoInfo:
    photo_id: str
    width: int
    height: int
    url: str


class PhotoService:
    def __init__(self, storage: BlobStorage, repo: PhotoRepo, ttl_s: int) -> None:
        self._storage, self._repo, self._ttl = storage, repo, ttl_s

    def _info(self, user_id: str, row: JsonDict) -> PhotoInfo:
        url = signed_url_for_user(
            self._storage, user_id, PHOTOS_BUCKET, str(row["storage_path"]), self._ttl
        )
        return PhotoInfo(str(row["id"]), int(row["width"]), int(row["height"]), url)

    def upload(self, user_id: str, raw: bytes, crop: CropBox | None) -> PhotoInfo:
        """Raises PhotoRejected for a bad image. The new object is stored before the old goes."""
        processed = process_photo(raw, crop)
        photo_id = str(uuid7())
        path = photo_path(user_id, photo_id)
        self._storage.put(PHOTOS_BUCKET, path, processed.webp, "image/webp")
        row: JsonDict = {
            "id": photo_id,
            "storage_path": path,
            "width": processed.width,
            "height": processed.height,
            "sha256": processed.sha256,
        }
        try:
            previous = self._repo.replace(user_id, row)
        except Exception:
            self._discard(user_id, photo_id)  # no row will ever point at the new object
            raise
        if previous:
            self._discard(user_id, str(previous["id"]))
        _log.info(
            "photo_saved", photo_id=photo_id, width=processed.width, bytes=len(processed.webp)
        )
        return self._info(user_id, row)

    def current(self, user_id: str) -> PhotoInfo | None:
        row = self._repo.current(user_id)
        return self._info(user_id, row) if row else None

    def delete(self, user_id: str) -> bool:
        row = self._repo.clear(user_id)
        if row:
            self._discard(user_id, str(row["id"]))
        return row is not None

    def _discard(self, user_id: str, photo_id: str) -> None:
        try:
            self._storage.delete_prefix(PHOTOS_BUCKET, f"{user_id}/{photo_id}")
        except StorageError:
            _log.warning("photo_object_not_removed", photo_id=photo_id)

    def payload(self, user_id: str, *, strict: bool = False) -> PhotoPayload | None:
        """The photo as the renderer needs it (hash plus an inline data URI), or None. A photo
        that cannot be read is left out, unless `strict` (then StorageError is raised)."""
        row = self._repo.current(user_id)
        if row is None:
            return None
        try:
            data = self._storage.get(PHOTOS_BUCKET, str(row["storage_path"]))
        except StorageError:
            _log.warning("photo_unreadable", photo_id=str(row["id"]))
            if strict:
                raise
            return None
        return PhotoPayload(str(row["sha256"]), photo_data_uri(data))
