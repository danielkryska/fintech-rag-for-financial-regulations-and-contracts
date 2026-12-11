"""Deterministic search texts for the two retrieval paths.

Glossary expansion is deferred to C6; the BM25 text is a keyword bag over the
standalone question and the embedding text is the standalone question itself.
Both preserve the typed placeholders so retrieval matches corpus placeholders.
"""

from __future__ import annotations

import re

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


def bm25_text(standalone_question: str) -> str:
    terms: list[str] = []
    seen: set[str] = set()
    for raw in _TOKEN.findall(standalone_question):
        term = raw.casefold()
        if len(term) <= 1 or term in _STOPWORDS or term in seen:
            continue
        seen.add(term)
        terms.append(term)
    text = " ".join(terms)
    if not text:
        text = standalone_question
    return text[:MAX_SEARCH_TEXT_CHARS]


def embedding_text(standalone_question: str) -> str:
    return standalone_question[:MAX_SEARCH_TEXT_CHARS]
