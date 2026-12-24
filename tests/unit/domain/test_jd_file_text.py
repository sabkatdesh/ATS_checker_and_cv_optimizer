"""A job post file becomes text, or a code that says why not. Type comes from the bytes."""

import io
import zipfile

import pytest
from pypdf import PdfWriter

from app.domain.jd.file_text import JdFileError, extract_text
from tests.fakes.jd_files import docx, pdf

BANGLA = "দায়িত্ব ও যোগ্যতা: পাঁচ বছরের অভিজ্ঞতা"


def _code(data: bytes) -> str:
    with pytest.raises(JdFileError) as caught:
        extract_text(data)
    return caught.value.code


def test_extract_txt_with_and_without_a_bom():
    assert extract_text(b"Senior engineer\nWe are hiring") == (
        "Senior engineer\nWe are hiring",
        "txt",
    )
    assert extract_text("Hiring".encode("utf-16"))[0] == "Hiring"


def test_extract_pdf():
    text, source = extract_text(pdf("We are hiring a welder"))
    assert source == "pdf" and "hiring a welder" in text


def test_extract_docx_keeps_paragraphs_and_bangla():
    assert extract_text(docx(["Senior engineer", BANGLA])) == (f"Senior engineer\n{BANGLA}", "docx")


def test_a_scanned_pdf_has_no_text():
    writer, out = PdfWriter(), io.BytesIO()
    writer.add_blank_page(width=200, height=200)
    writer.write(out)
    assert _code(out.getvalue()) == "JD_FILE_NO_TEXT"


def test_a_locked_pdf_is_named_as_locked():
    writer, out = PdfWriter(), io.BytesIO()
    writer.add_blank_page(width=200, height=200)
    writer.encrypt("secret")
    writer.write(out)
    assert _code(out.getvalue()) == "JD_FILE_LOCKED"


def test_a_locked_office_file_is_named_as_locked():
    assert _code(bytes.fromhex("d0cf11e0a1b11ae1") + b"\0" * 100) == "JD_FILE_LOCKED"


@pytest.mark.parametrize("data", [b"MZ\x90\x00\x03\x00", b"\x89PNG\r\n\x1a\n\0\0", b"a\0b"])
def test_a_renamed_binary_is_refused(data):
    assert _code(data) == "JD_FILE_TYPE"


def test_a_zip_that_is_not_a_word_file_is_refused():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("hello.txt", "x")
    assert _code(out.getvalue()) == "JD_FILE_TYPE"


def test_a_zip_bomb_stops_at_the_unpacked_cap():
    assert _code(docx(["x" * 6_000_000])) == "JD_FILE_TOO_LONG"


def test_a_dtd_in_a_docx_is_refused():
    body = b'<?xml version="1.0"?><!DOCTYPE d [<!ENTITY a "aaaa">]><d>&a;</d>'
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        z.writestr("word/document.xml", body)
    assert _code(out.getvalue()) == "JD_FILE_TYPE"


def test_eleven_pages_and_fifteen_thousand_characters_are_too_long():
    assert _code(pdf("page", pages=11)) == "JD_FILE_TOO_LONG"
    assert _code(b"word " * 3_001) == "JD_FILE_TOO_LONG"


def test_an_empty_file_has_no_text():
    assert _code(b"") == "JD_FILE_NO_TEXT"
    assert _code(b"   \n ") == "JD_FILE_NO_TEXT"
