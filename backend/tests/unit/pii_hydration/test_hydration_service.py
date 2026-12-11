from __future__ import annotations

import asyncio
import json

import pytest
from hydration_fakes import (
    MSG_ID,
    TENANT,
    USER_ID,
    FakeNer,
    FakePiiBlock,
    FakeRegistry,
    FakeVerify,
    harness,
    make_claims,
    make_query_message,
    message,
    span,
)

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.messaging import IncomingMessage
from rag.contracts.dtos import ChatTurn, QueryMessage
from rag.pii_hydration.business.limits import validate_limits
from rag.pii_worker.business.entity_matching import mention_keys
from rag.pii_worker.business.models import DetectedSpan, EntityType, Layer, Mention
from rag.pii_worker.repositories.registry import RegistryEntity


def _candidate(text: str, *, entity_id: str, placeholder: str) -> RegistryEntity:
    start = text.index("Jan Kowalski")
    mention = Mention(
        start=start,
        end=start + len("Jan Kowalski"),
        type=EntityType.PERSON,
        text="Jan Kowalski",
        score=0.99,
        layer=Layer.NER,
    )
    return RegistryEntity(
        entity_id=entity_id,
        placeholder=placeholder,
        keys=mention_keys(mention),
    )


def _run(harness, job: QueryMessage | None = None, *, bearer: str | None = "obo-token") -> None:
    asyncio.run(harness.service.handle_message(message(job, bearer=bearer)))


def test_known_corpus_name_resolves_to_its_corpus_placeholder() -> None:
    job = make_query_message()
    registry = FakeRegistry([_candidate(job.question, entity_id="e-17", placeholder="Person_17")])
    state = harness(
        ner=FakeNer([[span(job.question, "Jan Kowalski", EntityType.PERSON)]]),
        registry=registry,
    )

    _run(state, job)

    output = state.queue.messages[0].body
    assert "<Person_17>" in output.question
    assert "Jan Kowalski" not in output.question
    assert output.entityIds == ["e-17"]
    assert output.redactionCounts == {"Person": 1}
    assert output.piiBlock == ""
    assert state.pii_block.calls == [(TENANT, {})]


def test_unknown_name_gets_a_temporary_placeholder_and_encrypted_value() -> None:
    job = make_query_message()
    state = harness(
        ner=FakeNer([[span(job.question, "Jan Kowalski", EntityType.PERSON)]]),
    )

    _run(state, job)

    output = state.queue.messages[0].body
    assert "<Person_t1>" in output.question
    assert "Jan Kowalski" not in output.question
    assert output.entityIds == []
    assert output.redactionCounts == {"Person": 1}
    assert output.piiBlock == "OPAQUE-BLOCK"
    assert state.pii_block.calls == [(TENANT, {"<Person_t1>": "Jan Kowalski"})]


def test_ambiguous_corpus_match_keeps_all_candidate_ids_without_guessing() -> None:
    job = make_query_message()
    mention = Mention(
        start=job.question.index("Jan Kowalski"),
        end=job.question.index("Jan Kowalski") + len("Jan Kowalski"),
        type=EntityType.PERSON,
        text="Jan Kowalski",
        score=0.99,
        layer=Layer.NER,
    )
    keys = mention_keys(mention)
    registry = FakeRegistry(
        [
            RegistryEntity(entity_id="e-1", placeholder="Person_1", keys=keys),
            RegistryEntity(entity_id="e-2", placeholder="Person_2", keys=keys),
        ]
    )
    state = harness(
        ner=FakeNer([[span(job.question, "Jan Kowalski", EntityType.PERSON)]]),
        registry=registry,
    )

    _run(state, job)

    output = state.queue.messages[0].body
    assert "<Person_t1>" in output.question
    assert "<Person_1>" not in output.question
    assert "<Person_2>" not in output.question
    assert output.entityIds == ["e-1", "e-2"]
    assert state.pii_block.calls == [(TENANT, {"<Person_t1>": "Jan Kowalski"})]


def test_chat_context_is_redacted_too() -> None:
    turn = ChatTurn(role="user", text="Jan Kowalski agreed to the terms.")
    job = make_query_message(question="Summarize the agreement.", chatContext=[turn])
    state = harness(
        ner=FakeNer([[], [span(turn.text, "Jan Kowalski", EntityType.PERSON)]]),
    )

    _run(state, job)

    output = state.queue.messages[0].body
    assert output.question == "Summarize the agreement."
    assert output.chatContext[0].text == "<Person_t1> agreed to the terms."
    assert output.redactionCounts == {"Person": 1}
    assert state.pii_block.calls == [(TENANT, {"<Person_t1>": "Jan Kowalski"})]


def test_structured_identifier_is_redacted_by_the_rule_detector() -> None:
    iban = "CH93 0076 2011 6238 5295 7"
    job = make_query_message(question=f"Where was {iban} used?")
    state = harness(ner=FakeNer())

    _run(state, job)

    output = state.queue.messages[0].body
    assert "<Iban_t1>" in output.question
    assert iban not in output.question
    assert output.redactionCounts == {"Iban": 1}
    assert state.pii_block.calls == [(TENANT, {"<Iban_t1>": iban})]


def test_duplicate_mentions_share_one_temporary_key() -> None:
    question = "Jan Kowalski and Jan Kowalski signed."
    first = question.index("Jan Kowalski")
    second = question.index("Jan Kowalski", first + 1)
    spans = [
        DetectedSpan(
            start=first,
            end=first + len("Jan Kowalski"),
            type=EntityType.PERSON,
            score=0.99,
            layer=Layer.NER,
        ),
        DetectedSpan(
            start=second,
            end=second + len("Jan Kowalski"),
            type=EntityType.PERSON,
            score=0.99,
            layer=Layer.NER,
        ),
    ]
    job = make_query_message(question=question)
    state = harness(ner=FakeNer([spans]))

    _run(state, job)

    output = state.queue.messages[0].body
    assert output.question.count("<Person_t1>") == 2
    assert output.redactionCounts == {"Person": 2}
    assert list(state.pii_block.calls[0][1]) == ["<Person_t1>"]


def test_missing_obo_token_is_invalid_token() -> None:
    state = harness()

    with pytest.raises(PermanentError) as raised:
        _run(state, bearer=None)

    assert raised.value.code is ErrorCode.INVALID_TOKEN
    assert state.queue.messages == []


def test_token_for_another_user_is_forbidden() -> None:
    state = harness(verify=FakeVerify(make_claims(sub="someone-else")))

    with pytest.raises(PermanentError) as raised:
        _run(state)

    assert raised.value.code is ErrorCode.FORBIDDEN
    assert state.queue.messages == []


def test_token_for_another_tenant_is_forbidden() -> None:
    state = harness(verify=FakeVerify(make_claims(tenant="other-tenant")))

    with pytest.raises(PermanentError) as raised:
        _run(state)

    assert raised.value.code is ErrorCode.FORBIDDEN


def test_token_without_a_tenant_is_forbidden() -> None:
    state = harness(verify=FakeVerify(make_claims(tenant=None)))

    with pytest.raises(PermanentError) as raised:
        _run(state)

    assert raised.value.code is ErrorCode.FORBIDDEN


def test_the_verifier_receives_the_message_token() -> None:
    state = harness()

    _run(state)

    assert state.verify.calls == ["obo-token"]


def test_output_preserves_the_message_envelope() -> None:
    turn = ChatTurn(role="assistant", text="The supplier is liable.")
    job = make_query_message(
        mode="retrievalOnly",
        evaluation=True,
        chatContext=[turn],
        fileIds=["doc-1"],
    )
    state = harness(ner=FakeNer())

    _run(state, job)

    output = state.queue.messages[0].body
    assert output.msgId == MSG_ID
    assert output.userId == USER_ID
    assert output.tenant == TENANT
    assert output.entitlements == job.entitlements
    assert output.mode == "retrievalOnly"
    assert output.evaluation is True
    assert output.fileIds == ["doc-1"]
    assert output.chatContext[0].text == "The supplier is liable."


def test_absent_file_selection_becomes_an_empty_list() -> None:
    payload = make_query_message().model_dump(by_alias=True)
    payload.pop("fileIds")
    incoming = IncomingMessage(
        message_id="msg-1",
        receipt_handle="rh-1",
        body=json.dumps(payload),
        attributes={"Authorization": "Bearer obo-token"},
    )
    state = harness()

    asyncio.run(state.service.handle_message(incoming))

    assert state.queue.messages[0].body.fileIds == []


def test_the_queue_hop_uses_the_exchanged_token_and_message_id() -> None:
    state = harness()

    _run(state)

    queue_message = state.queue.messages[0]
    assert queue_message.queue == "rag-query-prep.fifo"
    assert queue_message.group_id == MSG_ID
    assert queue_message.dedup_id == MSG_ID
    assert queue_message.attributes["Authorization"] == "Bearer query-prep-token"
    assert state.exchange.calls == ["obo-token"]
    assert isinstance(queue_message.body, QueryMessage)


def test_the_audit_entry_is_counts_only() -> None:
    job = make_query_message()
    state = harness(ner=FakeNer([[span(job.question, "Jan Kowalski", EntityType.PERSON)]]))

    _run(state, job)

    entry = state.audit.entries[0]
    assert entry.stage == "pii-hydration"
    assert entry.msg_id == MSG_ID
    assert entry.actor_id == USER_ID
    assert entry.counts == {"Person": 1, "inReview": 0}
    rendered = entry.model_dump_json()
    assert "Jan Kowalski" not in rendered
    assert "question" not in rendered
    assert "piiBlock" not in rendered


def test_the_raw_name_never_reaches_the_output_body() -> None:
    job = make_query_message()
    state = harness(ner=FakeNer([[span(job.question, "Jan Kowalski", EntityType.PERSON)]]))

    _run(state, job)

    body = state.queue.messages[0].body
    assert "Jan Kowalski" not in body.model_dump_json()
    assert body.piiBlock == "OPAQUE-BLOCK"


def test_an_oversized_question_is_rejected_at_parse() -> None:
    payload = make_query_message().model_dump(by_alias=True)
    payload["question"] = "x" * 2001
    incoming = IncomingMessage(
        message_id="msg-1",
        receipt_handle="rh-1",
        body=json.dumps(payload),
        attributes={"Authorization": "Bearer obo-token"},
    )
    state = harness()

    with pytest.raises(PermanentError) as raised:
        asyncio.run(state.service.handle_message(incoming))

    assert raised.value.code is ErrorCode.VALIDATION_FAILED


def test_an_oversized_chat_context_is_rejected_at_parse() -> None:
    payload = make_query_message().model_dump(by_alias=True)
    payload["chatContext"] = [{"role": "user", "text": f"turn {index}"} for index in range(7)]
    incoming = IncomingMessage(
        message_id="msg-1",
        receipt_handle="rh-1",
        body=json.dumps(payload),
        attributes={"Authorization": "Bearer obo-token"},
    )
    state = harness()

    with pytest.raises(PermanentError) as raised:
        asyncio.run(state.service.handle_message(incoming))

    assert raised.value.code is ErrorCode.VALIDATION_FAILED


def test_an_inconsistent_ner_result_is_transient() -> None:
    state = harness(ner=FakeNer([]))

    with pytest.raises(TransientError):
        _run(state)


def test_a_pii_block_failure_prevents_the_commit() -> None:
    state = harness(
        ner=FakeNer([]),
        pii_block=FakePiiBlock(error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "kms")),
    )

    with pytest.raises(TransientError):
        _run(state)

    assert state.audit.entries == []
    assert state.queue.messages == []


def test_defensive_limits_reject_an_oversized_question() -> None:
    job = QueryMessage.model_construct(question="x" * 2001, chatContext=[])

    with pytest.raises(PermanentError) as raised:
        validate_limits(job)

    assert raised.value.code is ErrorCode.VALIDATION_FAILED


def test_defensive_limits_reject_an_oversized_chat_context() -> None:
    job = QueryMessage.model_construct(
        question="q",
        chatContext=[ChatTurn(role="user", text="turn")] * 7,
    )

    with pytest.raises(PermanentError) as raised:
        validate_limits(job)

    assert raised.value.code is ErrorCode.VALIDATION_FAILED


def test_an_oversized_pii_block_is_permanent() -> None:
    job = make_query_message()
    state = harness(
        ner=FakeNer([[span(job.question, "Jan Kowalski", EntityType.PERSON)]]),
        pii_block=FakePiiBlock(block="x" * 65_537),
    )

    with pytest.raises(PermanentError) as raised:
        _run(state, job)

    assert raised.value.code is ErrorCode.VALIDATION_FAILED
    assert state.queue.messages == []
