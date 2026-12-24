"""Profile photo processing: validate by content, fix orientation, crop, strip metadata."""

import base64
import hashlib
import io
from dataclasses import dataclass
from typing import Literal

from PIL import Image, ImageFile, ImageOps, UnidentifiedImageError

from app.rendering.manifest import PhotoShape

MAX_BYTES = 5 * 1024 * 1024
MIN_SIDE, MAX_SIDE = 300, 6000
MAX_PIXELS = 36_000_000
OUT_EDGE = 600
Image.MAX_IMAGE_PIXELS = MAX_PIXELS  # a larger header makes Pillow raise before any decode

Code = Literal["PHOTO_TYPE", "PHOTO_TOO_LARGE", "PHOTO_TOO_SMALL", "PHOTO_CORRUPT", "PHOTO_CROP"]


class PhotoRejected(Exception):  # noqa: N818
    """The upload cannot be used. The message is the code only: no filename, bytes or paths."""

    def __init__(self, code: Code) -> None:
        super().__init__(code)
        self.code: Code = code


@dataclass(frozen=True)
class CropBox:
    """Fractions (0..1) of the orientation-corrected image: left, top, width, height."""

    x: float
    y: float
    w: float
    h: float


@dataclass(frozen=True)
class ProcessedPhoto:
    webp: bytes
    width: int
    height: int
    sha256: str


def _looks_like_image(raw: bytes) -> bool:
    return (
        raw.startswith(b"\xff\xd8\xff")
        or raw.startswith(b"\x89PNG\r\n\x1a\n")
        or (raw[:4] == b"RIFF" and raw[8:12] == b"WEBP")
    )


def _check_box(box: CropBox) -> None:
    eps = 1e-6
    if not (0 <= box.x <= 1 and 0 <= box.y <= 1 and box.w > eps and box.h > eps):
        raise PhotoRejected("PHOTO_CROP")
    if box.x + box.w > 1 + eps or box.y + box.h > 1 + eps:
        raise PhotoRejected("PHOTO_CROP")


def _flatten(img: Image.Image) -> Image.Image:
    if img.mode in ("RGBA", "LA", "P"):
        rgba = img.convert("RGBA")
        base = Image.new("RGB", rgba.size, (255, 255, 255))
        base.paste(rgba, mask=rgba.getchannel("A"))
        return base
    return img.convert("RGB")


def process_photo(
    raw: bytes, crop: CropBox | None = None, shape: PhotoShape = "square"
) -> ProcessedPhoto:
    """A square WebP master (long edge <= 600 px) with no metadata. `shape` is applied by the
    template with object-fit, so the stored file stays reusable across templates."""
    ImageFile.LOAD_TRUNCATED_IMAGES = False  # another library may have flipped this global
    if len(raw) > MAX_BYTES:
        raise PhotoRejected("PHOTO_TOO_LARGE")
    if not _looks_like_image(raw):
        raise PhotoRejected("PHOTO_TYPE")
    if crop is not None:
        _check_box(crop)
    try:
        probe = Image.open(io.BytesIO(raw))
        width, height = probe.size
    except Image.DecompressionBombError:
        raise PhotoRejected("PHOTO_TOO_LARGE") from None
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError):
        raise PhotoRejected("PHOTO_CORRUPT") from None
    if width * height > MAX_PIXELS or max(width, height) > MAX_SIDE:
        raise PhotoRejected("PHOTO_TOO_LARGE")
    if min(width, height) < MIN_SIDE:
        raise PhotoRejected("PHOTO_TOO_SMALL")
    try:
        probe.seek(0)
        img = ImageOps.exif_transpose(probe)  # also drops the orientation tag
        img.load()
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise PhotoRejected("PHOTO_CORRUPT") from None
    img = _flatten(img)
    w, h = img.size
    if crop is not None:
        left, top = round(crop.x * w), round(crop.y * h)
        right, bottom = round((crop.x + crop.w) * w), round((crop.y + crop.h) * h)
        if min(right - left, bottom - top) < MIN_SIDE:
            raise PhotoRejected("PHOTO_TOO_SMALL")  # a sliver, or a crop too small to print
        img = img.crop((left, top, right, bottom))
    side = min(img.size)
    left, top = (img.width - side) // 2, (img.height - side) // 2
    img = img.crop((left, top, left + side, top + side))
    if side > OUT_EDGE:
        img = img.resize((OUT_EDGE, OUT_EDGE), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    img.save(out, "WEBP", quality=85, method=4)  # no exif/icc/xmp arguments: nothing is carried
    data = out.getvalue()
    return ProcessedPhoto(data, img.width, img.height, hashlib.sha256(data).hexdigest())


def photo_data_uri(webp: bytes) -> str:
    return "data:image/webp;base64," + base64.b64encode(webp).decode("ascii")
