"""The embedding text and content hash shared by the promotion builder and the
embedding worker.

The embedding text is the rendered section path, a blank line, then the redacted
core chunk text: the chunk text without the overlap head and tail that the
chunker adds between adjacent windows. The content hash is the SHA-256 of that
text after Unicode NFC normalisation and whitespace collapsing, so re-ingesting
unchanged content reuses the cached vector. The promotion builder writes the
same hash into ``manifest.contentHashes`` and the embedding worker uses it as the
cache key; one function keeps the two from drifting.
"""

from __future__ import annotations

import hashlib
import unicodedata
from collections.abc import Sequence

SECTION_PATH_SEPARATOR = " > "


def render_section_path(section_path: Sequence[str] | None) -> str:
    return SECTION_PATH_SEPARATOR.join(section_path or ())


def core_text(text: str, core: tuple[int, int] | None) -> str:
    if core is None:
        return text
    start, end = core
    return text[start:end]


def embedding_text(
    section_path: Sequence[str] | None,
    text: str,
    core: tuple[int, int] | None,
) -> str:
    return f"{render_section_path(section_path)}\n\n{core_text(text, core)}"


def content_hash(text: str) -> str:
    normalised = unicodedata.normalize("NFC", text)
    collapsed = " ".join(normalised.split())
    return hashlib.sha256(collapsed.encode("utf-8")).hexdigest()


def embedding_content_hash(
    section_path: Sequence[str] | None,
    text: str,
    core: tuple[int, int] | None,
) -> str:
    return content_hash(embedding_text(section_path, text, core))
