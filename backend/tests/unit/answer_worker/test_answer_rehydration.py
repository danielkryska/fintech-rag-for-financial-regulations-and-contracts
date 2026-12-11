from __future__ import annotations

from rag.answer_worker.business.rehydration import MAX_PLACEHOLDER_CHARS, Rehydrator


def test_a_placeholder_split_across_chunks_is_replaced_once() -> None:
    rehydrator = Rehydrator({"<Person_17>": "Synthetic Name"})

    out = ""
    for chunk in ["Hello <Per", "son_17", "> owns", " the account"]:
        out += rehydrator.feed(chunk)
    out += rehydrator.flush()

    assert out == "Hello Synthetic Name owns the account"
    assert rehydrator.substitutions == 1


def test_an_unknown_placeholder_stays_and_is_counted() -> None:
    rehydrator = Rehydrator({"<Person_17>": "Synthetic Name"})

    out = rehydrator.feed("Hi <Person_99>.") + rehydrator.flush()

    assert out == "Hi <Person_99>."
    assert rehydrator.unknown == 1
    assert rehydrator.substitutions == 0


def test_a_partial_placeholder_is_flushed_at_end_of_stream() -> None:
    rehydrator = Rehydrator({"<Person_17>": "Synthetic Name"})

    held = rehydrator.feed("Hello <Per")

    assert held == "Hello "
    assert rehydrator.flush() == "<Per"


def test_multiple_placeholders_are_replaced() -> None:
    rehydrator = Rehydrator({"<Person_17>": "Anna", "<Iban_t1>": "CH93"})

    out = rehydrator.feed("<Person_17> paid to <Iban_t1>.") + rehydrator.flush()

    assert out == "Anna paid to CH93."
    assert rehydrator.substitutions == 2


def test_an_overlong_partial_placeholder_is_released() -> None:
    rehydrator = Rehydrator({})

    out = rehydrator.feed("<" + "a" * (MAX_PLACEHOLDER_CHARS + 1))

    assert out.startswith("<")
    assert rehydrator.flush() == ""
