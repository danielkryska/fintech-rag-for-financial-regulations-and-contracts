from __future__ import annotations

import re

from rag.context_builder.business.allowed_keys import collect_keys
from rag.contracts.dtos import PromptPassage

_CONTRACT_KEY = re.compile(r"^<[A-Za-z]+_(?:t)?[0-9]+>$")


def _passage(text: str, n: int = 1) -> PromptPassage:
    return PromptPassage(
        n=n,
        chunkId="0000000000000001",
        title="Liability",
        pageStart=1,
        pageEnd=1,
        text=text,
    )


def test_keys_are_collected_from_the_question_and_passages() -> None:
    question = "When is <Person_17> liable?"
    passages = [_passage("The supplier is not liable for <Person_t1> or <Person_17>.")]

    keys = collect_keys(question, passages)

    assert keys == ["<Person_17>", "<Person_t1>"]


def test_keys_are_deduplicated_and_sorted() -> None:
    passages = [_passage("<Iban_t1> and <Person_17>.", n=1), _passage("<Iban_t1>.", n=2)]

    keys = collect_keys("Who is <Person_17>?", passages)

    assert keys == ["<Iban_t1>", "<Person_17>"]


def test_no_placeholders_means_no_keys() -> None:
    assert collect_keys("What is the notice period?", [_passage("Thirty days.")]) == []


def test_shapes_that_the_contract_rejects_are_ignored() -> None:
    keys = collect_keys("What about <word_word> and <Person_17>?", [_passage("<other_word>.")])

    assert keys == ["<Person_17>"]
    assert all(_CONTRACT_KEY.match(key) for key in keys)
