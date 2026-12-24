"""Profile photo rows (the image itself lives in the private `photos` bucket)."""

from typing import Protocol

from app.ports.repositories import JsonDict

PHOTOS_BUCKET = "photos"


def photo_path(user_id: str, photo_id: str) -> str:
    """Own folder per photo, so one `delete_prefix(user/photo)` removes exactly that object."""
    return f"{user_id}/{photo_id}/photo.webp"


class PhotoRepo(Protocol):
    def current(self, user_id: str) -> JsonDict | None:
        """The default profile's photo row (id, storage_path, width, height, sha256), or None."""
        ...

    def replace(self, user_id: str, photo: JsonDict) -> JsonDict | None:
        """Insert `photo` and make it the default profile's photo. Returns the previous row."""
        ...

    def clear(self, user_id: str) -> JsonDict | None:
        """Detach and delete the current photo row. Returns it, or None when there was none."""
        ...
