from __future__ import annotations

from rag.query_prep.business.search_text import (
    MAX_SEARCH_TEXT_CHARS,
    bm25_text,
    embedding_text,
)


def test_bm25_text_removes_stopwords_and_keeps_placeholders() -> None:
    text = bm25_text("When is the supplier not liable for <Person_17>?")

    assert text == "supplier not liable person_17"


def test_bm25_text_deduplicates_terms() -> None:
    assert bm25_text("supplier supplier liability") == "supplier liability"


def test_bm25_text_falls_back_to_the_question_when_all_terms_are_stopwords() -> None:
    question = "What is the?"

    assert bm25_text(question) == question


def test_embedding_text_is_the_standalone_question() -> None:
    question = "When is the supplier not liable for <Person_17>?"

    assert embedding_text(question) == question


def test_search_texts_are_bounded() -> None:
    question = "supplier " * 1000

    assert len(bm25_text(question)) <= MAX_SEARCH_TEXT_CHARS
    assert len(embedding_text(question)) <= MAX_SEARCH_TEXT_CHARS
