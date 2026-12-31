"""The closing and the name never end up alone on a new page."""

import io

import pypdfium2 as pdfium
import pytest

from app.rendering.cover_letter_pdf import CoverLetterService

SENTENCE = "I keep careful records and share them with the team every week. "


def pages(pdf: bytes) -> list[str]:
    document = pdfium.PdfDocument(io.BytesIO(pdf))
    return [page.get_textpage().get_text_range() for page in document]


@pytest.mark.parametrize("tone", ["formal", "conversational"])
def test_the_signature_takes_the_closing_paragraph_with_it(tone: str) -> None:
    service = CoverLetterService()
    split_seen = False
    # Grow the letter line by line across the page boundary.
    for lines in range(20, 60):
        letter = {
            "salutation": "Dear Hiring Manager,",
            "opening_paragraph": "",
            "body_paragraphs": [SENTENCE * 2] * (lines // 3) + [SENTENCE] * (lines % 3),
            "closing_paragraph": "Thank you for reading this closing paragraph.",
            "sign_off": "Kind regards",
        }
        found = pages(
            service.render_to_pdf(cl_data=letter, tone=tone, candidate_name="Asha Rahman")
        )
        if len(found) > 1:
            split_seen = True
            assert "closing paragraph" in found[-1], (lines, found[-1])
            break
    assert split_seen
