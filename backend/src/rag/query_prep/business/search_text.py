"""Deterministic search texts for the two retrieval paths.

The BM25 text is a keyword bag over the standalone question plus the glossary
definitions of any acronym it contains; the embedding text expands each found
acronym inline as ``ACR (definition)``. Both preserve the typed placeholders so
retrieval matches corpus placeholders.
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from rag.query_prep.business.glossary import expand_embedding_text

MAX_SEARCH_TEXT_CHARS = 4_000

_TOKEN = re.compile(r"[A-Za-z0-9_]+")

_STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "has",
        "have",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "was",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "with",
    }
)


def bm25_text(
    standalone_question: str,
    expansions: Mapping[str, str] | None = None,
) -> str:
    terms: list[str] = []
    seen: set[str] = set()
    _add_terms(standalone_question, terms, seen)
    for _acronym, definition in sorted((expansions or {}).items()):
        _add_terms(definition, terms, seen)
    text = " ".join(terms)
    if not text:
        text = standalone_question
    return text[:MAX_SEARCH_TEXT_CHARS]


def embedding_text(
    standalone_question: str,
    expansions: Mapping[str, str] | None = None,
) -> str:
    if expansions:
        text = expand_embedding_text(standalone_question, expansions)
    else:
        text = standalone_question
    return text[:MAX_SEARCH_TEXT_CHARS]


def _add_terms(text: str, terms: list[str], seen: set[str]) -> None:
    for raw in _TOKEN.findall(text):
        term = raw.casefold()
        if len(term) <= 1 or term in _STOPWORDS or term in seen:
            continue
        seen.add(term)
        terms.append(term)
