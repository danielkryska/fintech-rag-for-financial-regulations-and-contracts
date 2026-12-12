from __future__ import annotations

import re
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

from rag.context_builder.business import tier as evidence_tier
from rag.contracts import dtos
from rag.contracts.codegen import REPO_ROOT, load_schemas
from rag.query_prep.business import risk_rules

SCHEMAS = load_schemas()
SCHEMA_REGISTRY = Registry().with_resources(
    (
        str(schema["$id"]),
        Resource.from_contents(schema, default_specification=DRAFT202012),
    )
    for schema in SCHEMAS.values()
)
TS_PATH = REPO_ROOT / "ui" / "src" / "api" / "types.ts"

PIPELINE_MESSAGES = (
    "query-message",
    "prepared-query-message",
    "context-requested",
    "answer-requested",
)
STREAM_EVENT_TYPES = frozenset({"status", "token", "citation", "final", "error"})


def _example(key: str, index: int = 0) -> dict[str, Any]:
    return dict(SCHEMAS[key]["examples"][index])


def _schema_errors(key: str, payload: dict[str, Any]) -> list[str]:
    validator = Draft202012Validator(SCHEMAS[key], registry=SCHEMA_REGISTRY)
    return [error.message for error in validator.iter_errors(payload)]


def _turn(index: int) -> dict[str, str]:
    return {"role": "user", "text": f"turn {index}"}


def test_question_request_bounds_the_question_and_chat_context() -> None:
    example = _example("question-request")

    accepted = dict(example)
    accepted["question"] = "q" * 2000
    accepted["chatContext"] = [_turn(index) for index in range(6)]
    dtos.QuestionRequest.model_validate(accepted)

    with pytest.raises(ValidationError):
        dtos.QuestionRequest.model_validate({**accepted, "question": "q" * 2001})

    with pytest.raises(ValidationError):
        dtos.QuestionRequest.model_validate(
            {**accepted, "chatContext": [_turn(index) for index in range(7)]}
        )


def test_question_request_file_selection_is_optional() -> None:
    example = _example("question-request")

    parsed = dtos.QuestionRequest.model_validate(example)
    assert parsed.fileIds == example["fileIds"]

    without_selection = dict(example)
    del without_selection["fileIds"]
    assert dtos.QuestionRequest.model_validate(without_selection).fileIds is None

    with pytest.raises(ValidationError):
        dtos.QuestionRequest.model_validate({**example, "fileIds": None})


def test_question_accepted_returns_the_message_id_and_stream_url() -> None:
    example = _example("question-accepted")

    accepted = dtos.QuestionAccepted.model_validate(example)

    assert accepted.msgId == example["msgId"]
    assert accepted.streamUrl.endswith(example["msgId"])


def test_stream_event_contract_covers_the_five_event_types() -> None:
    schema = SCHEMAS["stream-event"]

    assert set(schema["properties"]["type"]["enum"]) == STREAM_EVENT_TYPES
    assert {str(example["type"]) for example in schema["examples"]} == STREAM_EVENT_TYPES


@pytest.mark.parametrize("index", range(5))
def test_stream_event_examples_parse_with_their_type(index: int) -> None:
    event = dtos.StreamEvent.model_validate(_example("stream-event", index))

    assert event.type in STREAM_EVENT_TYPES
    if event.type == "final":
        assert event.outcome is dtos.StreamOutcome.answered
        assert event.usage is not None


def test_stream_event_requires_the_field_for_its_type() -> None:
    token = _example("stream-event", 1)
    del token["text"]
    assert _schema_errors("stream-event", token)

    error = _example("stream-event", 4)
    del error["code"]
    assert _schema_errors("stream-event", error)

    citation = _example("stream-event", 2)
    del citation["chunkId"]
    assert _schema_errors("stream-event", citation)


def test_chunk_passage_returns_the_redacted_passage() -> None:
    example = _example("chunk-passage")

    parsed = dtos.ChunkPassage.model_validate(example)
    assert parsed.chunkId == example["chunkId"]
    assert parsed.docId == example["docId"]
    assert parsed.pageStart >= 1
    assert "<Person_17>" in parsed.text

    with pytest.raises(ValidationError):
        dtos.ChunkPassage.model_validate({**example, "piiBlock": "x"})

    assert _schema_errors("chunk-passage", {**example, "pageStart": 0})

    typescript = TS_PATH.read_text(encoding="utf-8")
    assert "export interface ChunkPassage {" in typescript
    assert "chunkId: string;" in typescript


def test_feedback_rejects_free_text() -> None:
    example = _example("feedback")

    with pytest.raises(ValidationError):
        dtos.Feedback.model_validate({**example, "comment": "wrong clause"})

    assert SCHEMAS["feedback"]["additionalProperties"] is False


def test_feedback_requires_a_reason_code_when_down() -> None:
    down = _example("feedback", 1)
    assert dtos.Feedback.model_validate(down).reasonCode == "WRONG_CLAUSE"

    incomplete = dict(down)
    del incomplete["reasonCode"]
    assert _schema_errors("feedback", incomplete)

    up = _example("feedback")
    assert dtos.Feedback.model_validate(up).reasonCode is None


@pytest.mark.parametrize("key", PIPELINE_MESSAGES)
def test_pipeline_messages_never_carry_the_user_jwt(key: str) -> None:
    properties = set(SCHEMAS[key]["properties"])

    assert properties.isdisjoint({"token", "jwt", "authorization", "accessToken", "bearer"})
    assert "piiBlock" in properties


def test_query_message_keeps_the_pii_block_opaque() -> None:
    schema = SCHEMAS["query-message"]

    assert schema["properties"]["piiBlock"]["type"] == "string"

    message = dtos.QueryMessage.model_validate(_example("query-message"))

    assert isinstance(message.piiBlock, str)
    assert message.redactionCounts == {"Person": 1}


def test_answer_requested_carries_the_resolved_pii_block_and_citation_map() -> None:
    example = _example("answer-requested")

    answer = dtos.AnswerRequested.model_validate(example)

    assert answer.outcome == "ready"
    assert answer.prompt is not None
    assert answer.prompt.allowedKeys == ["<Person_17>"]
    assert answer.citationMap == {"1": "0000000000000001"}
    assert answer.piiBlock == {"<Person_17>": "Synthetic Name"}
    assert answer.riskTier == "standard"
    assert answer.mode == "normal"


def test_answer_requested_risk_reasons_fit_the_schema_item_constraint() -> None:
    reasons_schema = SCHEMAS["answer-requested"]["properties"]["riskReasons"]["anyOf"][0]
    item = reasons_schema["items"]
    pattern = re.compile(item["pattern"])
    risk_codes = {
        risk_rules.ENTITY_PRESENT,
        risk_rules.INJECTION_FLAG,
        risk_rules.FOLLOW_UP,
        risk_rules.MULTIPLE_SUBQUESTIONS,
        risk_rules.INTENT_RISK,
        risk_rules.LOOKUP_INTENT,
        risk_rules.MODEL_UNAVAILABLE,
        risk_rules.NO_LOW_SIGNAL,
    }
    evidence_reasons = {
        evidence_tier.RERANK_NOT_APPLIED,
        evidence_tier.RETRIEVAL_DEGRADED,
        evidence_tier.LOW_TOP_SCORE,
        evidence_tier.LOW_MARGIN,
        evidence_tier.NON_GENERAL_CLASS,
        evidence_tier.PLACEHOLDER_IN_PASSAGE,
        "NO_SEARCH_INFO",
    }
    emitted = {
        *risk_codes,
        *evidence_reasons,
        evidence_tier.STANDARD_PROVISIONAL,
        evidence_tier.GENERAL_ONLY,
    }

    assert len(risk_codes) + len(evidence_reasons) <= reasons_schema["maxItems"]
    for code in emitted:
        assert pattern.fullmatch(code), code
        assert len(code) <= item["maxLength"]

    worst_case = {
        **_example("answer-requested"),
        "riskReasons": sorted(risk_codes | evidence_reasons),
    }
    assert not _schema_errors("answer-requested", worst_case)

    dto_field = dtos.AnswerRequested.model_fields["riskReasons"]
    assert any(
        getattr(metadata, "max_length", None) == reasons_schema["maxItems"]
        for metadata in dto_field.metadata
    )
    typescript = TS_PATH.read_text(encoding="utf-8")
    assert "riskReasons?: string[] | null;" in typescript


def test_answer_prompt_requires_the_rendered_system_instructions() -> None:
    example = _example("answer-prompt")

    parsed = dtos.AnswerPrompt.model_validate(example)
    assert parsed.system == example["system"]

    without_system = dict(example)
    del without_system["system"]
    assert _schema_errors("answer-prompt", without_system)

    assert "system: string;" in TS_PATH.read_text(encoding="utf-8")


def test_answer_prompt_allows_corpus_and_temporary_placeholder_keys() -> None:
    example = _example("answer-prompt")

    with_temporary = {
        **example,
        "allowedKeys": ["<Person_17>", "<Person_t1>"],
    }
    assert not _schema_errors("answer-prompt", with_temporary)
    assert dtos.AnswerPrompt.model_validate(with_temporary).allowedKeys == [
        "<Person_17>",
        "<Person_t1>",
    ]

    malformed = {**example, "allowedKeys": ["Person_17"]}
    assert _schema_errors("answer-prompt", malformed)


def test_answer_requested_forwards_the_evaluation_flag() -> None:
    example = _example("answer-requested")

    assert dtos.AnswerRequested.model_validate(example).evaluation is False
    assert dtos.AnswerRequested.model_validate({**example, "evaluation": True}).evaluation is True

    without_evaluation = dict(example)
    del without_evaluation["evaluation"]
    assert dtos.AnswerRequested.model_validate(without_evaluation).evaluation is False
    assert "evaluation?: boolean;" in TS_PATH.read_text(encoding="utf-8")


def test_answer_requested_enforces_the_conditional_outcome_fields() -> None:
    ready = _example("answer-requested", 0)
    without_prompt = dict(ready)
    del without_prompt["prompt"]
    assert _schema_errors("answer-requested", without_prompt)
    dtos.AnswerRequested.model_validate(ready)

    for index in (1, 2):
        outcome = _example("answer-requested", index)
        without_reason = dict(outcome)
        del without_reason["reasonCode"]
        assert _schema_errors("answer-requested", without_reason)
        dtos.AnswerRequested.model_validate(outcome)


def test_prepared_query_message_enforces_the_outcome_fields() -> None:
    prepared = _example("prepared-query-message")
    without_query = dict(prepared)
    del without_query["bm25Query"]
    assert _schema_errors("prepared-query-message", without_query)

    without_glossary = dict(prepared)
    del without_glossary["glossaryVersion"]
    assert _schema_errors("prepared-query-message", without_glossary)

    denied = _example("prepared-query-message", 1)
    without_reason = dict(denied)
    del without_reason["reasonCode"]
    assert _schema_errors("prepared-query-message", without_reason)

    parsed = dtos.PreparedQueryMessage.model_validate(prepared)
    assert parsed.outcome == "prepared"
    assert parsed.provisionalTier is not None
    assert parsed.glossaryVersion == 1

    refused = dtos.PreparedQueryMessage.model_validate(denied)
    assert refused.glossaryVersion is None


def test_context_requested_requires_passages_for_results() -> None:
    results = _example("context-requested")
    without_passages = dict(results)
    del without_passages["passages"]
    assert _schema_errors("context-requested", without_passages)

    insufficient = dtos.ContextRequested.model_validate(_example("context-requested", 1))

    assert insufficient.outcome == "insufficientContext"
    assert insufficient.passages is None
    assert insufficient.reasonCode == "LOW_SCORE"


def test_context_requested_carries_the_standalone_question_for_results() -> None:
    results = _example("context-requested")
    parsed = dtos.ContextRequested.model_validate(results)
    assert parsed.standaloneQuestion == results["standaloneQuestion"]

    without_question = dict(results)
    del without_question["standaloneQuestion"]
    assert _schema_errors("context-requested", without_question)

    nulled = {**results, "standaloneQuestion": None}
    assert _schema_errors("context-requested", nulled)

    insufficient = _example("context-requested", 1)
    assert dtos.ContextRequested.model_validate(insufficient).standaloneQuestion is None
    assert not _schema_errors("context-requested", insufficient)
    assert _schema_errors(
        "context-requested",
        {**insufficient, "standaloneQuestion": "A question?"},
    )

    denied = _example("context-requested", 2)
    assert dtos.ContextRequested.model_validate(denied).standaloneQuestion is None
    assert not _schema_errors("context-requested", denied)
    assert _schema_errors("context-requested", {**denied, "standaloneQuestion": "A question?"})

    typescript = TS_PATH.read_text(encoding="utf-8")
    assert "standaloneQuestion?: string | null;" in typescript


@pytest.mark.parametrize("key", ("query-message", "prepared-query-message", "context-requested"))
def test_pipeline_contracts_share_one_entitlements_shape(key: str) -> None:
    assert SCHEMAS[key]["properties"]["entitlements"]["$ref"] == "entitlements.schema.json"


def test_typescript_parenthesises_union_array_items() -> None:
    typescript = TS_PATH.read_text(encoding="utf-8")

    assert 'classes: ("general" | "regulated" | "client")[];' in typescript
    assert 'foundBy: ("bm25" | "dense")[];' in typescript
    assert (
        'degraded?: ("RERANK_FALLBACK" | "RERANK_DOWN" | "ONE_RETRIEVER")[] | null;' in typescript
    )
