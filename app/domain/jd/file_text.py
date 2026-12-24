"""A job post file (PDF, DOCX or plain text) to text. The type comes from the first bytes,
never the name. The file is untrusted: sizes are capped before anything is parsed."""

import io
import zipfile
from collections.abc import Callable
from typing import Literal
from xml.etree import ElementTree

from app.domain.parsing.input_validator import MAX_INPUT_CHARS

Source = Literal["pdf", "docx", "txt"]
MAX_PAGES = 10
MAX_XML_BYTES = 5 * 1024 * 1024
_OLE = bytes.fromhex("d0cf11e0a1b11ae1")  # old Word files, and encrypted ones
_BOMS = (b"\xff\xfe", b"\xfe\xff")
_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class JdFileError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


PdfReader = Callable[[bytes], str]


def extract_text(data: bytes, read_pdf: PdfReader | None = None) -> tuple[str, Source]:
    """Raises JdFileError. `read_pdf` runs the PDF reader elsewhere (a child process)."""
    if data.startswith(b"%PDF-"):
        source: Source = "pdf"
        text = (read_pdf or _default_pdf)(data)
    elif data.startswith(b"PK\x03\x04"):
        source, text = "docx", _docx(data)
    elif data.startswith(_OLE):
        raise JdFileError("JD_FILE_LOCKED")
    else:
        source, text = "txt", _plain(data)
    text = text.replace("\r\n", "\n").strip()
    if not text:
        raise JdFileError("JD_FILE_NO_TEXT")
    if len(text) > MAX_INPUT_CHARS:
        raise JdFileError("JD_FILE_TOO_LONG")
    return text, source


def _default_pdf(data: bytes) -> str:
    from app.rendering.pdf_text import pdf_text  # pypdfium2 only when a PDF arrives

    return pdf_text(data)


def _plain(data: bytes) -> str:
    try:
        text = data.decode("utf-16" if data.startswith(_BOMS) else "utf-8-sig")
    except UnicodeError:
        raise JdFileError("JD_FILE_TYPE") from None
    if any(c < " " and c not in "\t\n\r\f" for c in text):
        raise JdFileError("JD_FILE_TYPE")
    return text


def _docx(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            with archive.open("word/document.xml") as part:
                xml = part.read(MAX_XML_BYTES + 1)
    except Exception:  # not a zip, no such part, encrypted or damaged
        raise JdFileError("JD_FILE_TYPE") from None
    if len(xml) > MAX_XML_BYTES:
        raise JdFileError("JD_FILE_TOO_LONG")
    if b"<!DOCTYPE" in xml or b"<!ENTITY" in xml or b"\0" in xml:  # no DTD, no UTF-16 disguise
        raise JdFileError("JD_FILE_TYPE")
    try:
        root = ElementTree.fromstring(xml)  # noqa: S314 - DTDs are refused above
    except ElementTree.ParseError:
        raise JdFileError("JD_FILE_TYPE") from None
    lines = ["".join(_runs(p)) for p in root.iter(f"{_W}p")]
    return "\n".join(line for line in lines if line.strip())


def _runs(paragraph: ElementTree.Element) -> list[str]:
    marks = {f"{_W}tab": "\t", f"{_W}br": "\n"}
    return [
        (e.text or "") if e.tag == f"{_W}t" else marks[e.tag]
        for e in paragraph.iter()
        if e.tag == f"{_W}t" or e.tag in marks
    ]
