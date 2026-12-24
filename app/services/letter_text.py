"""The edited letter is plain text; the PDF template wants its parts. No words are dropped."""

import re

_SALUTATION_CHARS = 80
_SIGN_OFF_LINES, _SIGN_OFF_CHARS = 3, 60


def letter_from_text(text: str) -> dict[str, str | list[str]]:
    """Blocks are split on blank lines: salutation, opening, body, closing, sign-off. The
    sender's name is part of the text, so it is not added again."""
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text.replace("\r\n", "\n")) if b.strip()]
    salutation = sign_off = ""
    if len(blocks) > 1 and "\n" not in blocks[0] and len(blocks[0]) <= _SALUTATION_CHARS:
        salutation = blocks.pop(0)
    if len(blocks) > 1:
        lines = blocks[-1].split("\n")
        if len(lines) <= _SIGN_OFF_LINES and all(len(x) <= _SIGN_OFF_CHARS for x in lines):
            sign_off = blocks.pop()
    closing = blocks.pop() if len(blocks) > 1 else ""
    return {
        "salutation": salutation,
        "opening_paragraph": blocks[0] if blocks else "",
        "body_paragraphs": blocks[1:],
        "closing_paragraph": closing,
        "sign_off": sign_off,
    }
