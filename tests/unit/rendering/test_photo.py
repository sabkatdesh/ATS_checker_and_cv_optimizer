"""Photo processing: only real images, bounded size, orientation applied, metadata gone."""

import hashlib
import io
import struct
import zlib

import pytest
from PIL import Image

from app.rendering.photo import CropBox, PhotoRejected, photo_data_uri, process_photo


def make(
    fmt: str = "JPEG", size: tuple[int, int] = (800, 1000), exif: bytes | None = None
) -> bytes:
    img = Image.new("RGB", size, (200, 40, 40))
    for x in range(0, size[0], 40):  # not a flat colour, so crops are distinguishable
        for y in range(0, min(size[1], 40)):
            img.putpixel((x, y), (0, 0, 255))
    out = io.BytesIO()
    kwargs = {"exif": exif} if exif else {}
    img.save(out, fmt, **kwargs)
    return out.getvalue()


def code(raw: bytes, **kw: object) -> str:
    with pytest.raises(PhotoRejected) as err:
        process_photo(raw, **kw)  # type: ignore[arg-type]
    return err.value.code


def test_jpeg_png_and_webp_are_accepted() -> None:
    for fmt in ("JPEG", "PNG", "WEBP"):
        out = process_photo(make(fmt))
        assert Image.open(io.BytesIO(out.webp)).format == "WEBP"


def test_output_is_a_square_with_the_long_edge_at_most_600() -> None:
    out = process_photo(make("JPEG", (3000, 2000)))
    assert (out.width, out.height) == (600, 600)
    small = process_photo(make("JPEG", (400, 500)))
    assert (small.width, small.height) == (400, 400)  # never upscaled


def test_hash_matches_the_stored_bytes() -> None:
    out = process_photo(make())
    assert out.sha256 == hashlib.sha256(out.webp).hexdigest()


def test_a_pdf_renamed_to_jpg_is_rejected_by_content() -> None:
    assert code(b"%PDF-1.7\n" + b"0" * 5000) == "PHOTO_TYPE"


def test_gif_and_empty_input_are_rejected() -> None:
    assert code(b"GIF89a" + b"\0" * 4000) == "PHOTO_TYPE"
    assert code(b"") == "PHOTO_TYPE"


def test_over_five_megabytes_is_rejected_before_decoding() -> None:
    assert code(b"\xff\xd8\xff" + b"0" * (5 * 1024 * 1024)) == "PHOTO_TOO_LARGE"


def png_header(width: int, height: int) -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00" * 10)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def test_decompression_bomb_is_rejected_from_the_header() -> None:
    assert code(png_header(20000, 20000)) == "PHOTO_TOO_LARGE"
    assert code(png_header(7000, 400)) == "PHOTO_TOO_LARGE"  # one side over 6000


def test_too_small_is_rejected() -> None:
    assert code(make("PNG", (299, 600))) == "PHOTO_TOO_SMALL"
    assert code(make("PNG", (600, 299))) == "PHOTO_TOO_SMALL"
    process_photo(make("PNG", (300, 300)))


def test_truncated_image_is_rejected() -> None:
    raw = make("JPEG", (1200, 1200))
    assert code(raw[: len(raw) // 2]) == "PHOTO_CORRUPT"


def test_exif_orientation_is_applied_then_all_metadata_removed() -> None:
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90 degrees clockwise to display
    exif[0x010F] = "SecretCamera"
    gps = exif.get_ifd(0x8825)
    gps[1], gps[2] = "N", (23.0, 45.0, 0.0)
    wide = make("JPEG", (1000, 400), exif=exif.tobytes())
    assert Image.open(io.BytesIO(wide)).getexif().get(0x010F) == "SecretCamera"
    out = process_photo(wide, crop=CropBox(0, 0, 1, 1))
    # Rotated: the stored 1000x400 becomes 400x1000, so the cropped square is 400 px.
    assert (out.width, out.height) == (400, 400)
    img = Image.open(io.BytesIO(out.webp))
    assert dict(img.getexif()) == {} and not img.info.get("icc_profile")
    assert b"SecretCamera" not in out.webp and b"Exif" not in out.webp and b"XMP" not in out.webp


def test_crop_box_selects_the_requested_region() -> None:
    img = Image.new("RGB", (1000, 1000), (255, 255, 255))
    img.paste((255, 0, 0), (0, 0, 500, 500))  # red top-left quadrant
    buf = io.BytesIO()
    img.save(buf, "PNG")
    out = process_photo(buf.getvalue(), crop=CropBox(0, 0, 0.5, 0.5))
    px = Image.open(io.BytesIO(out.webp)).convert("RGB").getpixel((out.width // 2, out.height // 2))
    assert px[0] > 230 and px[1] < 40 and px[2] < 40


@pytest.mark.parametrize(
    "box",
    [
        CropBox(0, 0, 0, 0.5),
        CropBox(0.6, 0, 0.5, 0.5),
        CropBox(-0.1, 0, 0.5, 0.5),
        CropBox(0, 0, 1.2, 1),
    ],
)
def test_crop_box_outside_the_image_is_rejected(box: CropBox) -> None:
    assert code(make(), crop=box) == "PHOTO_CROP"


def test_transparent_png_is_flattened_onto_white() -> None:
    img = Image.new("RGBA", (400, 400), (0, 0, 0, 0))
    buf = io.BytesIO()
    img.save(buf, "PNG")
    out = process_photo(buf.getvalue())
    px = Image.open(io.BytesIO(out.webp)).convert("RGB").getpixel((200, 200))
    assert min(px) > 240


def test_data_uri_is_webp() -> None:
    assert photo_data_uri(process_photo(make()).webp).startswith("data:image/webp;base64,")


def test_rejection_messages_never_echo_content() -> None:
    with pytest.raises(PhotoRejected) as err:
        process_photo(b"%PDF-secret-name.jpg" + b"0" * 100)
    assert "secret" not in str(err.value)


def test_a_sliver_crop_is_rejected_not_crashed() -> None:
    buf = io.BytesIO()
    Image.new("RGB", (4000, 4000), (200, 200, 200)).save(buf, "PNG")
    with pytest.raises(PhotoRejected) as err:
        process_photo(buf.getvalue(), crop=CropBox(0.5, 0.5, 1e-5, 1e-5))
    assert err.value.code == "PHOTO_TOO_SMALL"
