"""PDF pages to WebP images."""

import io

import pypdfium2 as pdfium
from PIL import Image

PREVIEW_WIDTH = 1240
THUMB_WIDTH = 360
WEBP_QUALITY = 82


def _render_pages(pdf: bytes, width: int) -> list[Image.Image]:
    doc = pdfium.PdfDocument(pdf)
    try:
        pages = []
        for index in range(len(doc)):
            page = doc[index]
            scale = width / page.get_width()
            pages.append(page.render(scale=scale).to_pil().convert("RGB"))
        return pages
    finally:
        doc.close()


def to_webp(img: Image.Image, width: int) -> bytes:
    if img.width != width:
        img = img.resize((width, round(img.height * width / img.width)), Image.Resampling.LANCZOS)
    out = io.BytesIO()
    img.save(out, "WEBP", quality=WEBP_QUALITY, method=4)
    return out.getvalue()


def rasterise(pdf: bytes, width: int) -> list[bytes]:
    """One WebP per page, `width` pixels wide."""
    return [to_webp(img, width) for img in _render_pages(pdf, width)]
