"""Typed placeholder rendering and span replacement."""

from __future__ import annotations

from collections.abc import Sequence


def render_placeholder(key: str) -> str:
    return f"<{key}>"


def review_placeholder(number: int) -> str:
    return f"<Review_{number}>"


def replace_mentions(
    text: str,
    replacements: Sequence[tuple[int, int, str]],
) -> str:
    parts: list[str] = []
    cursor = 0
    for start, end, placeholder in sorted(replacements):
        parts.append(text[cursor:start])
        parts.append(placeholder)
        cursor = end
    parts.append(text[cursor:])
    return "".join(parts)
