"""Turning the edited plain text back into the letter's parts."""

import pytest

from app.rendering.cover_letter_pdf import cover_letter_plain_text
from app.services.letter_text import letter_from_text

LETTER = {
    "salutation": "Dear Hiring Manager,",
    "opening_paragraph": "Your billing team needs a backend engineer.",
    "body_paragraphs": ["I built REST services.", "I cut processing time."],
    "closing_paragraph": "I would like to talk.",
    "sign_off": "Sincerely,",
}


def test_round_trip_of_a_generated_letter():
    parsed = letter_from_text(cover_letter_plain_text(LETTER, "Test Person"))
    assert parsed == {**LETTER, "sign_off": "Sincerely,\nTest Person"}


def test_one_block_is_the_opening():
    parsed = letter_from_text("I am a long single paragraph. " * 5)
    assert parsed["salutation"] == "" and parsed["sign_off"] == ""
    assert parsed["opening_paragraph"].startswith("I am") and parsed["body_paragraphs"] == []


@pytest.mark.parametrize("text", ["Hi", "Dear Sir,\n\nThanks", "a\n\n\n\nb\r\n\r\nc"])
def test_no_words_are_lost(text):
    parsed = letter_from_text(text)
    joined = " ".join(
        [
            parsed["salutation"],
            parsed["opening_paragraph"],
            *parsed["body_paragraphs"],
            parsed["closing_paragraph"],
            parsed["sign_off"],
        ]
    )
    assert joined.split() == text.split()


def test_bangla_letter():
    text = "প্রিয় মহোদয়,\n\nআমি আবেদন করছি।\n\nবিনীত,\nরহিম"
    parsed = letter_from_text(text)
    assert parsed["salutation"] == "প্রিয় মহোদয়," and parsed["sign_off"] == "বিনীত,\nরহিম"
