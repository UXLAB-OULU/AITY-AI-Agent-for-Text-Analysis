"""Remove the references section from a document's cleaned text at upload (ADR-007 §4.5)."""

from __future__ import annotations

import re
from typing import Final

#: Headings that start a references section, matched case-insensitively.
REFERENCE_HEADINGS: Final[tuple[str, ...]] = (
    "references",
    "reference list",
    "literature cited",
    "bibliography",
    "works cited",
)

# Optional section number: Arabic ("7", "7.") or a well-formed Roman numeral ("VII", "VII.").
# A sub-section number such as "7.1" never matches, and neither does a word like "civil".
_ROMAN = r"(?=[mdclxvi])m{0,3}(?:cm|cd|d?c{0,3})(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})"
_NUMBER = rf"(?:\d+|{_ROMAN})(?:\.[ \t]*|[ \t]+)"
_HEADINGS = "|".join(h.replace(" ", r"[ \t]+") for h in REFERENCE_HEADINGS)

#: A whole line holding only a references heading: number, heading, optional colon.
_HEADING_LINE: Final = re.compile(
    rf"^[ \t]*(?:{_NUMBER})?(?:{_HEADINGS})[ \t]*:?[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)


def remove_references(text: str) -> str:
    """Cut the text from the first references heading line that starts in its second half.

    `text` must already be cleaned (clean_text()); the result is cleaned too and never
    empty. A text without such a line is returned unchanged. Known gaps (ADR-007 §6):
    headings not in REFERENCE_HEADINGS (e.g. "Sources") and a heading that shares its line
    with the first entry are not detected.
    """
    # A line counts when its start lies at or after half the text: start * 2 >= len(text).
    match = _HEADING_LINE.search(text, (len(text) + 1) // 2)
    if match is None:
        return text
    return text[: match.start()].rstrip()


__all__ = ["REFERENCE_HEADINGS", "remove_references"]
