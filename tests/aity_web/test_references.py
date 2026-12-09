"""remove_references(): the references section is cut at upload (ADR-007 §4.5)."""

from __future__ import annotations

import pytest

from aity_web.services.cache_key import clean_text
from aity_web.services.references import REFERENCE_HEADINGS, remove_references

BODY = "\n\n".join(
    f"Paragraph {i}. The model reads the paper and writes a short summary of it." for i in range(12)
)
ENTRIES = "[1] A. Author. A title. Journal, 2020.\n[2] B. Author. Another title. 2021."


def paper(heading: str, *, body: str = BODY, entries: str = ENTRIES) -> str:
    """A cleaned text whose references heading starts well inside the second half."""
    return clean_text(f"{body}\n\n{heading}\n{entries}")


# --- cut from the heading to the end ---


@pytest.mark.parametrize("heading", ["References", "Reference List", "Literature Cited",
                                     "Bibliography", "Works Cited"])
def test_each_heading_is_cut(heading):
    assert remove_references(paper(heading)) == BODY


def test_heading_list_is_the_adr_007_list():
    """"Sources" is a known gap (ADR-007 §6), not on the list."""
    assert REFERENCE_HEADINGS == (
        "references", "reference list", "literature cited", "bibliography", "works cited"
    )


@pytest.mark.parametrize("heading", ["REFERENCES", "references", "rEfErEnCeS", "WORKS CITED"])
def test_case_is_ignored(heading):
    assert remove_references(paper(heading)) == BODY


@pytest.mark.parametrize("heading", ["7 References", "7. References", "12.References",
                                     "VII. REFERENCES", "VII References", "iv. Bibliography"])
def test_arabic_and_roman_numbering(heading):
    assert remove_references(paper(heading)) == BODY


@pytest.mark.parametrize("heading", ["References:", "References :", "7. Works Cited:"])
def test_trailing_colon(heading):
    assert remove_references(paper(heading)) == BODY


@pytest.mark.parametrize("heading", ["  References", "Works   Cited", "\tReference \t List"])
def test_extra_spaces(heading):
    assert remove_references(paper(heading)) == BODY


def test_heading_on_the_last_line():
    assert remove_references(paper("References", entries="")) == BODY


# --- left unchanged ---


def test_heading_in_the_first_half_is_ignored():
    text = clean_text(f"Contents\nReferences\n\n{BODY}")   # e.g. a table of contents entry
    assert remove_references(text) == text


@pytest.mark.parametrize("line", [
    "References to earlier work are given in Section 2.",
    "References [1] A. Author. A title. 2020.",   # heading merged with the first entry (pypdf)
    "7.1 References",                             # a sub-section number does not count
    "Civil References",                           # not a Roman numeral
    "The References",
])
def test_lines_that_are_not_a_heading(line):
    text = paper(line)
    assert remove_references(text) == text


@pytest.mark.parametrize("word", ["Reference", "Referenced", "Further Reading", "Notes",
                                  "Acknowledgements", "Sources", "Sources:"])
def test_near_miss_and_unlisted_headings(word):
    text = paper(word)
    assert remove_references(text) == text


def test_text_without_any_heading_is_unchanged():
    assert remove_references(BODY) is BODY


@pytest.mark.parametrize("text", ["", "x", "References"])
def test_tiny_texts(text):
    assert remove_references(text) == text   # a heading at position 0 is in the first half


# --- position ---


def test_first_heading_in_the_second_half_wins():
    text = paper("References", entries=f"{ENTRIES}\n\nAppendix A\nBibliography\nMore.")
    assert remove_references(text) == BODY


def test_heading_in_each_half_cuts_at_the_second_half_one():
    text = clean_text(f"Intro.\nReferences\n\n{BODY}\n\nBibliography\n{ENTRIES}")
    assert remove_references(text) == clean_text(f"Intro.\nReferences\n\n{BODY}")


def test_heading_starting_exactly_at_half_is_cut():
    head = "a" * 20 + "\n"                  # 21 characters before the heading line
    tail = "References\n" + "b" * 10        # 21 characters from the heading on
    text = head + tail
    assert text.index("References") * 2 == len(text)
    assert remove_references(text) == "a" * 20


def test_heading_one_character_before_half_is_not_cut():
    head = "a" * 20 + "\n"
    tail = "References\n" + "b" * 11        # the heading now starts just before half
    text = head + tail
    assert text.index("References") * 2 == len(text) - 1
    assert remove_references(text) == text


# --- output ---


@pytest.mark.parametrize("heading", ["References", "7. Bibliography:"])
def test_result_is_clean_and_never_empty(heading):
    out = remove_references(paper(heading, body=f"{BODY}\n\n\n   "))
    assert out and clean_text(out) == out
