from __future__ import annotations

import asyncio

import pytest
from bff_fakes import (
    MSG_ID,
    FakeAudit,
    FakeEntitlements,
    FakeExchange,
    FakeQuestions,
    FakeQueue,
    FakeQuota,
    FixedClock,
    Harness,
    make_entitlements,
)

from rag.bff.business.intake import QuestionIntakeService
from rag.bff.business.quota import QuotaGate
from rag.bff.uow import BffUnitOfWork
from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.contracts.dtos import QueryMessage, QuestionRequest

RESERVE_TOKENS = 1_000


def _request(**overrides: object) -> QuestionRequest:
    values: dict[str, object] = {
        "question": "When is the supplier not liable under the service agreement?",
        "chatContext": [],
    }
    values.update(overrides)
    return QuestionRequest.model_validate(values)


def _harness(
    *,
    entitlements: FakeEntitlements | None = None,
    quota: FakeQuota | None = None,
    exchange: FakeExchange | None = None,
) -> Harness:
    resolved = entitlements or FakeEntitlements()
    quota_gate = quota or FakeQuota()
    questions = FakeQuestions()
    audit = FakeAudit()
    queue = FakeQueue()
    exchange = exchange or FakeExchange()

    def unit_of_work() -> BffUnitOfWork:
        return BffUnitOfWork(questions, audit, queue)

    service = QuestionIntakeService(
        resolved,
        QuotaGate(quota_gate, reserve_tokens=RESERVE_TOKENS, clock=lambda: 100.0),
        unit_of_work,
        exchange,
        stream_path="/stream",
        clock=FixedClock(),
        id_factory=lambda: MSG_ID,
    )
    return Harness(
        service=service,
        entitlements=resolved,
        quota=quota_gate,
        questions=questions,
        audit=audit,
        queue=queue,
        exchange=exchange,
    )


def _ask(harness: Harness, request: QuestionRequest | None = None):
    return asyncio.run(
        harness.service.ask(
            request or _request(),
            user_id="u-1017",
            caller_token="caller-token",
            scope="chat",
        )
    )


def test_ask_returns_the_message_id_and_stream_url() -> None:
    accepted = _ask(_harness())

    assert accepted.msgId == MSG_ID
    assert accepted.streamUrl == f"/stream/{MSG_ID}"


def test_ask_writes_the_question_record_audit_and_message() -> None:
    harness = _harness()

    _ask(harness)

    assert len(harness.questions.records) == 1
    record = harness.questions.records[0]
    assert record.msg_id == MSG_ID
    assert record.user_id == "u-1017"
    assert record.tenant == "acme"

    assert len(harness.audit.entries) == 1
    audit = harness.audit.entries[0]
    assert audit.stage == "intake"
    assert audit.msg_id == MSG_ID
    assert audit.actor_id == "u-1017"
    assert audit.counts["questionChars"] == len(
        "When is the supplier not liable under the service agreement?"
    )

    assert len(harness.queue.messages) == 1
    message = harness.queue.messages[0]
    assert message.queue == "rag-pii-hydration.fifo"
    assert message.group_id == MSG_ID
    assert message.dedup_id == MSG_ID


def test_the_message_carries_the_raw_question_and_empty_redaction_fields() -> None:
    harness = _harness()

    _ask(harness, _request(chatContext=[{"role": "user", "text": "Context turn"}]))

    body = harness.queue.messages[0].body
    assert isinstance(body, QueryMessage)
    assert body.question == "When is the supplier not liable under the service agreement?"
    assert body.chatContext[0].text == "Context turn"
    assert body.entityIds == []
    assert body.redactionCounts == {}
    assert body.piiBlock == ""
    assert body.mode == "normal"
    assert body.evaluation is False
    assert body.tenant == "acme"
    assert body.userId == "u-1017"


def test_entitlements_are_resolved_for_the_caller_and_forwarded() -> None:
    harness = _harness(
        entitlements=FakeEntitlements(make_entitlements(groups=frozenset({"/acme/zurich"})))
    )

    _ask(harness)

    assert harness.entitlements.calls == ["u-1017"]
    assert harness.quota.calls == [
        {"tenant": "acme", "user_id": "u-1017", "tokens": RESERVE_TOKENS, "now": 100.0}
    ]
    entitlements = harness.queue.messages[0].body.entitlements
    assert entitlements.groups == ["/acme/zurich"]
    assert entitlements.roles == ["user"]
    assert entitlements.scopes == ["chat"]
    assert entitlements.classes == ["general", "regulated", "client"]


def test_the_exchanged_token_travels_only_in_the_message_attribute() -> None:
    harness = _harness()

    _ask(harness)

    message = harness.queue.messages[0]
    assert harness.exchange.calls == ["caller-token"]
    assert message.attributes["Authorization"] == "Bearer exchanged-token"
    serialized = message.body_json()
    assert "caller-token" not in serialized
    assert "exchanged-token" not in serialized


def test_quota_exhaustion_degrades_to_retrieval_only() -> None:
    harness = _harness(quota=FakeQuota(reserved=False))

    accepted = _ask(harness)

    assert accepted.msgId == MSG_ID
    assert harness.queue.messages[0].body.mode == "retrievalOnly"
    assert harness.audit.entries[0].counts["retrievalOnly"] == 1


def test_quota_store_failure_degrades_to_retrieval_only() -> None:
    harness = _harness(
        quota=FakeQuota(error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "down"))
    )

    accepted = _ask(harness)

    assert accepted.msgId == MSG_ID
    assert harness.queue.messages[0].body.mode == "retrievalOnly"


def test_an_unexpected_quota_failure_degrades_to_retrieval_only() -> None:
    harness = _harness(quota=FakeQuota(error=RuntimeError("boom")))

    accepted = _ask(harness)

    assert accepted.msgId == MSG_ID
    assert harness.queue.messages[0].body.mode == "retrievalOnly"


def test_an_oversized_directory_entitlement_fails_closed() -> None:
    too_many = frozenset(f"/acme/g{i}" for i in range(65))
    harness = _harness(entitlements=FakeEntitlements(make_entitlements(groups=too_many)))

    with pytest.raises(PermanentError) as raised:
        _ask(harness)

    assert raised.value.code is ErrorCode.ENTITLEMENT_MISSING
    assert harness.queue.messages == []


def test_an_empty_entitlement_set_fails_closed() -> None:
    harness = _harness(entitlements=FakeEntitlements(make_entitlements(groups=frozenset())))

    with pytest.raises(PermanentError) as raised:
        _ask(harness)

    assert raised.value.code is ErrorCode.ENTITLEMENT_MISSING
    assert harness.questions.records == []
    assert harness.queue.messages == []


def test_an_unreachable_directory_fails_closed() -> None:
    harness = _harness(
        entitlements=FakeEntitlements(
            error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "directory down")
        )
    )

    with pytest.raises(TransientError):
        _ask(harness)

    assert harness.queue.messages == []


def test_file_selection_is_optional_and_serialised_as_an_empty_list() -> None:
    harness = _harness()

    _ask(harness)

    body = harness.queue.messages[0].body
    assert body.fileIds == []
    assert '"fileIds":[]' in harness.queue.messages[0].body_json()


def test_file_selection_is_forwarded_when_present() -> None:
    harness = _harness()

    _ask(harness, _request(fileIds=["doc-geneva"]))

    body = harness.queue.messages[0].body
    assert body.fileIds == ["doc-geneva"]


def test_a_rejection_writes_a_counts_only_intake_audit() -> None:
    harness = _harness()

    asyncio.run(
        harness.service.reject(
            user_id="u-1017",
            tenant="acme",
            reason_code="VALIDATION_FAILED",
        )
    )

    entry = harness.audit.entries[-1]
    assert entry.stage == "intake"
    assert entry.outcome == "rejected"
    assert entry.reason_code == "VALIDATION_FAILED"
    assert entry.tenant == "acme"
    assert entry.actor_id == "u-1017"
    assert entry.counts == {"rejected": 1}
    assert entry.msg_id is None
    assert harness.questions.records == []
    assert harness.queue.messages == []


def test_a_failed_rejection_audit_does_not_change_the_response_path() -> None:
    harness = _harness()
    harness.audit.error = TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "down")

    asyncio.run(
        harness.service.reject(
            user_id="u-1017",
            tenant="acme",
            reason_code="INTERNAL",
        )
    )
