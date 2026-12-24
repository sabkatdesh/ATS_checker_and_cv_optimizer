"""The text of an uploaded PDF. Parsing runs in the render child process: a hostile file can
crash only that child, never the API."""

import json

import pypdfium2 as pdfium

from app.domain.jd.file_text import MAX_PAGES, JdFileError


def pdf_text(data: bytes) -> str:
    try:
        document = pdfium.PdfDocument(data)
    except pdfium.PdfiumError as exc:
        locked = "password" in str(exc).lower()
        raise JdFileError("JD_FILE_LOCKED" if locked else "JD_FILE_TYPE") from None
    try:
        if len(document) > MAX_PAGES:
            raise JdFileError("JD_FILE_TOO_LONG")
        return "\n".join(page.get_textpage().get_text_range() for page in document)
    finally:
        document.close()


def pdf_text_job(data: bytes) -> bytes:
    """For the pool: an error crosses the process line as a code, never as a message."""
    try:
        return json.dumps({"text": pdf_text(data)}).encode()
    except JdFileError as exc:
        return json.dumps({"error": exc.code}).encode()


def page_count(data: bytes) -> int:
    """Pages of a PDF we rendered ourselves; 1 when it cannot be read."""
    import pypdfium2 as pdfium

    try:
        document = pdfium.PdfDocument(data)
    except pdfium.PdfiumError:
        return 1
    try:
        return len(document)
    finally:
        document.close()
