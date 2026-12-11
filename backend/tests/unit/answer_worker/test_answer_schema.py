from __future__ import annotations

from rag.answer_worker.business.answer_schema import (
    parse_answer_payload,
    structured_output_instruction,
)
from rag.answer_worker.business.model_routing import attempt_models, model_for


def test_a_valid_payload_is_parsed() -> None:
    payload = parse_answer_payload('{"segments": ["one", "two"], "citations": [1, 2]}')

    assert payload is not None
    assert payload.segments == ["one", "two"]
    assert payload.citations == [1, 2]
    assert payload.text == "one two"


def test_a_fenced_payload_is_parsed() -> None:
    payload = parse_answer_payload('```json\n{"segments": ["answer [1]"], "citations": [1]}\n```')

    assert payload is not None
    assert payload.segments == ["answer [1]"]


def test_an_invalid_or_extra_field_payload_is_rejected() -> None:
    assert parse_answer_payload("not json") is None
    assert parse_answer_payload('{"segments": ["a [1]"], "citations": [1], "extra": 1}') is None
    assert parse_answer_payload('{"segments": [], "citations": [1]}') is None
    assert parse_answer_payload('{"segments": ["a [1]"], "citations": []}') is None


def test_the_instruction_lists_the_allowed_keys() -> None:
    instruction = structured_output_instruction(["<Person_17>", "<Date_3>"])

    assert '"segments"' in instruction
    assert '"citations"' in instruction
    assert "<Person_17>, <Date_3>" in instruction


def test_model_routing_uses_the_tier_model() -> None:
    assert model_for("low", standard_model="std", low_model="low") == "low"
    assert model_for("standard", standard_model="std", low_model="low") == "std"


def test_attempts_regenerate_once_and_a_low_tier_escalates() -> None:
    assert attempt_models("standard", standard_model="std", low_model="low") == (
        ("std", False),
        ("std", False),
    )
    assert attempt_models("low", standard_model="std", low_model="low") == (
        ("low", False),
        ("std", True),
    )
