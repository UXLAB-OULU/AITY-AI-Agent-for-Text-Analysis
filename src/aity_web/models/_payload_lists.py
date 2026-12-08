"""Normalising and issue checks for the keyword and topic-label lists of comparison and
synthesis payloads (ADR-010 §4.3, §4.4).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping


def normalize_keywords(values: Iterable[str]) -> list[str]:
    """Strip and lowercase; drop empty strings and duplicates, keeping the first."""
    out: list[str] = []
    for value in values:
        clean = value.strip().lower()
        if clean and clean not in out:
            out.append(clean)
    return out


def normalize_labels(values: Iterable[str]) -> list[str]:
    """Strip; drop empty strings and case-insensitive duplicates, keeping the first spelling."""
    out: list[str] = []
    seen: set[str] = set()
    for value in values:
        clean = value.strip()
        key = clean.casefold()
        if clean and key not in seen:
            seen.add(key)
            out.append(clean)
    return out


def over_limit(lists: Mapping[str, list[str]], limit: int) -> list[str]:
    """One issue per list longer than limit."""
    return [
        f"{name}: {len(values)} (at most {limit})"
        for name, values in lists.items() if len(values) > limit
    ]


def in_several(lists: Mapping[str, list[str]], what: str) -> list[str]:
    """One issue per item (compared case-insensitively) found in more than one of the lists."""
    names = ", ".join(lists)
    count: dict[str, int] = {}
    spelling: dict[str, str] = {}
    for values in lists.values():
        for key in {v.casefold() for v in values}:
            count[key] = count.get(key, 0) + 1
        for value in values:
            spelling.setdefault(value.casefold(), value)
    return [
        f"{what} {spelling[key]!r} is in more than one of {names}"
        for key in spelling if count[key] > 1
    ]
