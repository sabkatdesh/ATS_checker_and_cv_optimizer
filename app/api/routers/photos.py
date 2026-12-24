import asyncio
from collections.abc import AsyncGenerator

from fastapi import APIRouter, Depends, Header, Request, Response
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartParser

from app.api.deps import get_container, require_user_id
from app.api.errors import AppError
from app.api.schemas.photos import PhotoResponse
from app.container import Container
from app.rendering.photo import MAX_BYTES, CropBox, PhotoRejected
from app.services.photos import PhotoInfo

router = APIRouter()

_MULTIPART_OVERHEAD = 64 * 1024
_REJECTIONS: dict[str, tuple[int, str, str]] = {
    "PHOTO_TYPE": (415, "Unsupported photo", "Use a JPEG, PNG or WebP photo."),
    "PHOTO_TOO_LARGE": (413, "Photo too large", "Use a photo under 5 MB and under 6000 pixels."),
    "PHOTO_TOO_SMALL": (422, "Photo too small", "Use a photo at least 300 by 300 pixels."),
    "PHOTO_CORRUPT": (422, "Photo unreadable", "This photo could not be read. Try another one."),
    "PHOTO_CROP": (422, "Invalid crop", "The crop area is outside the photo."),
}
_CROP_FIELDS = ("crop_x", "crop_y", "crop_w", "crop_h")


def _rejected(code: str) -> AppError:
    status, title, detail = _REJECTIONS[code]
    return AppError(code, status, title, detail)


async def _capped(request: Request) -> AsyncGenerator[bytes, None]:
    """The request body, refused as soon as it passes the size cap (never buffered beyond it)."""
    seen = 0
    async for chunk in request.stream():
        seen += len(chunk)
        if seen > MAX_BYTES + _MULTIPART_OVERHEAD:
            raise PhotoRejected("PHOTO_TOO_LARGE")
        yield chunk


def _crop(fields: dict[str, str]) -> CropBox | None:
    given = [f for f in _CROP_FIELDS if fields.get(f)]
    if not given:
        return None
    try:
        if len(given) != len(_CROP_FIELDS):
            raise ValueError
        x, y, w, h = (float(fields[f]) for f in _CROP_FIELDS)
    except ValueError:
        raise PhotoRejected("PHOTO_CROP") from None
    return CropBox(x, y, w, h)


@router.post("/profile/photo", status_code=201, response_model=PhotoResponse)
async def upload_photo(
    request: Request, authorization: str = Header(None), c: Container = Depends(get_container)
) -> PhotoInfo:
    """Upload the profile photo: multipart `file` plus optional crop_x/crop_y/crop_w/crop_h."""
    user_id = require_user_id(c, authorization)
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_BYTES + _MULTIPART_OVERHEAD:
        raise _rejected("PHOTO_TOO_LARGE")
    try:
        parser = MultiPartParser(request.headers, _capped(request), max_files=1, max_fields=8)
        form = await parser.parse()
        upload = form.get("file")
        if not isinstance(upload, UploadFile):
            raise PhotoRejected("PHOTO_TYPE")
        raw = await upload.read(MAX_BYTES + 1)
        crop = _crop({k: str(v) for k, v in form.items() if k in _CROP_FIELDS})
        # Decoding and storage are blocking work: keep them off the event loop.
        return await asyncio.to_thread(c.photos.upload, user_id, raw, crop)
    except PhotoRejected as exc:
        raise _rejected(exc.code) from None
    except (ValueError, KeyError):  # malformed multipart
        raise _rejected("PHOTO_TYPE") from None


@router.get("/profile/photo", response_model=PhotoResponse)
def get_photo(
    authorization: str = Header(None), c: Container = Depends(get_container)
) -> PhotoInfo:
    user_id = require_user_id(c, authorization)
    info = c.photos.current(user_id)
    if info is None:
        raise AppError("PHOTO_NOT_FOUND", 404, "No photo", "No profile photo has been uploaded.")
    return info


@router.delete("/profile/photo", status_code=204)
def delete_photo(
    authorization: str = Header(None), c: Container = Depends(get_container)
) -> Response:
    user_id = require_user_id(c, authorization)
    c.photos.delete(user_id)
    return Response(status_code=204)
