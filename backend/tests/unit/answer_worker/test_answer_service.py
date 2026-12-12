from __future__ import annotations

import asyncio
import json

import pytest
from answer_fakes import (
    CHUNK1,
    DEFAULT_ANSWER,
    MSG_ID,
    FakeClaimVerifier,
    FakeLLM,
    FakeStream,
    FakeVerify,
    harness,
    make_claims,
    make_denied,
    make_insufficient,
    make_ready,
    make_retrieval_only,
    message,
)

from rag.answer_worker.business import service as service_module
from rag.commons.errors import ErrorCode, PermanentError, TransientError


def _run(state, job=None, *, bearer: str | None = "obo-token") -> None:
    asyncio.run(state.service.handle_message(message(job, bearer=bearer)))


def _events(state) -> list:
    return state.stream.events


def _texts(events) -> str:
    return "".join(event.text or "" for event in events if event.type == "token")


def test_a_low_tier_answer_is_buffered_validated_and_then_streamed() -> None:
    state = harness(llm=FakeLLM(chunk_size=5))

    _run(state, make_ready(riskTier="low"))

    events = _events(state)
    assert [event.type for event in events] == ["status", "token", "citation", "final"]
    assert _texts(events) == "Synthetic Name is not liable for indirect losses [1]."
    assert state.llm.models == ["low-model"]
    record = state.audit.records[0]
    assert record.risk_tier == "low"
    assert record.escalated == 0
    assert record.outcome == "ok"


def test_the_answer_audit_records_the_tier_reasons_and_classifier_versions() -> None:
    state = harness(llm=FakeLLM(chunk_size=5))

    _run(
        state,
        make_ready(
            riskTier="low",
            riskReasons=["LOOKUP_INTENT"],
            classifierVersion="risk-v7",
            evidenceVersion="evidence-v1",
        ),
    )

    record = state.audit.records[0]
    assert record.risk_tier == "low"
    assert record.risk_reasons == ["LOOKUP_INTENT"]
    assert record.classifier_version == "risk-v7"
    assert record.evidence_version == "evidence-v1"


def test_a_low_tier_answer_that_fails_validation_escalates_once() -> None:
    llm = FakeLLM(
        text_by_model={"low-model": "No citation here"},
        chunk_size=100,
    )
    state = harness(llm=llm)

    _run(state, make_ready(riskTier="low"))

    assert llm.models == ["low-model", None]
    assert _texts(_events(state)) == "Synthetic Name is not liable for indirect losses [1]."
    record = state.audit.records[0]
    assert record.escalated == 1
    assert record.outcome == "ok"
    assert record.tokens_in == 20
    assert record.tokens_out == 10


def test_an_escalated_answer_that_also_fails_returns_insufficient_context() -> None:
    llm = FakeLLM(
        text_by_model={"low-model": "No citation", "": "Still no citation"},
        chunk_size=100,
    )
    state = harness(llm=llm)

    _run(state, make_ready(riskTier="low"))

    events = _events(state)
    assert events[-1].type == "final"
    assert events[-1].outcome == "insufficientContext"
    record = state.audit.records[0]
    assert record.outcome == "skipped"
    assert record.reason_code == "INVALID_JSON"
    assert record.escalated == 1
    assert state.usage.calls[0]["tokens_in"] == 20


def _payload(segments: list[str], citations: list[int]) -> str:
    return json.dumps({"segments": segments, "citations": citations})


def test_structured_segments_are_rehydrated_and_cited_in_order() -> None:
    second = "0000000000000002"
    job = make_ready(citationMap={"1": CHUNK1, "2": second})
    llm = FakeLLM(
        _payload(
            ["<Person_17> is liable [1].", "Indirect losses are excluded [2]."],
            [1, 2],
        ),
        chunk_size=7,
    )
    state = harness(llm=llm)

    _run(state, job)

    events = _events(state)
    assert [event.type for event in events] == [
        "status",
        "token",
        "citation",
        "citation",
        "final",
    ]
    assert _texts(events) == ("Synthetic Name is liable [1]. Indirect losses are excluded [2].")
    citations = [event for event in events if event.type == "citation"]
    assert [(event.n, event.chunkId) for event in citations] == [(1, CHUNK1), (2, second)]
    assert events[-1].outcome == "answered"


def test_a_placeholder_split_across_token_events_is_rehydrated_once(monkeypatch) -> None:
    monkeypatch.setattr(service_module, "STREAM_CHUNK_CHARS", 3)
    llm = FakeLLM(_payload(["<Person_17> is liable [1]."], [1]), chunk_size=100)
    state = harness(llm=llm)

    _run(state)

    events = _events(state)
    assert len([event for event in events if event.type == "token"]) > 1
    assert _texts(events) == "Synthetic Name is liable [1]."
    assert state.audit.records[0].rehydrated == 1


def test_invalid_json_regenerates_once_then_answers() -> None:
    llm = FakeLLM(texts=["not json", DEFAULT_ANSWER])
    state = harness(llm=llm)

    _run(state)

    assert llm.calls == 2
    assert _events(state)[-1].outcome == "answered"
    record = state.audit.records[0]
    assert record.outcome == "ok"
    assert record.escalated == 0


def test_pii_like_output_is_rejected_after_the_retry() -> None:
    pii = _payload(["Contact analyst@bank.ch [1]."], [1])
    llm = FakeLLM(texts=[pii, pii])
    state = harness(llm=llm)

    _run(state)

    assert llm.calls == 2
    assert _events(state)[-1].outcome == "insufficientContext"
    assert state.audit.records[0].reason_code == "PII_EMAIL"
    assert "analyst@bank.ch" not in _texts(_events(state))
    assert not [event for event in _events(state) if event.type == "token"]
    assert "analyst@bank.ch" not in state.audit.records[0].model_dump_json()


def test_the_model_never_sees_the_resolved_pii_value() -> None:
    state = harness(llm=FakeLLM())

    _run(state)

    rendered = state.llm.prompts[0].model_dump_json()
    assert "<Person_17>" in rendered
    assert "Synthetic Name" not in rendered


def test_verification_not_entailed_regenerates_once_then_insufficient() -> None:
    verifier = FakeClaimVerifier("not_entailed")
    state = harness(claim_verifier=verifier)

    _run(state)

    assert state.llm.calls == 2
    assert len(verifier.calls) == 2
    assert _events(state)[-1].outcome == "insufficientContext"
    assert state.audit.records[0].reason_code == "NOT_ENTAILED"


def test_verification_not_ready_holds_the_answer() -> None:
    verifier = FakeClaimVerifier("not_ready")
    state = harness(claim_verifier=verifier)

    with pytest.raises(TransientError) as raised:
        _run(state)

    assert raised.value.code is ErrorCode.NOT_READY
    events = _events(state)
    assert [event.type for event in events] == ["status", "error"]
    assert events[-1].code == "NOT_READY"
    assert state.audit.records == []
    assert state.usage.calls == []


def test_verification_entailed_allows_the_answer() -> None:
    verifier = FakeClaimVerifier("entailed")
    state = harness(claim_verifier=verifier)

    _run(state)

    assert _events(state)[-1].outcome == "answered"
    assert verifier.calls == [
        (
            ["<Person_17> is not liable for indirect losses [1]."],
            ["<Person_17> is liable for direct losses."],
        )
    ]


def test_rehydration_uses_only_the_entitled_values() -> None:
    state = harness()

    _run(state, make_ready(piiBlock={}))

    events = _events(state)
    assert "<Person_17>" in _texts(events)
    assert "Synthetic Name" not in _texts(events)
    record = state.audit.records[0]
    assert record.rehydrated == 0
    assert record.unknown_keys == 1


def test_a_standard_tier_answer_uses_the_client_default_model() -> None:
    state = harness(llm=FakeLLM(chunk_size=5))

    _run(state, make_ready())

    assert state.llm.models == [None]
    assert state.audit.records[0].escalated == 0


def test_a_normal_answer_streams_tokens_citations_and_final() -> None:
    state = harness(llm=FakeLLM(chunk_size=5))

    _run(state)

    events = _events(state)
    assert events[0].type == "status"
    assert events[0].status == "generating"
    assert all(event.type == "token" for event in events[1:-2])
    assert events[-2].type == "citation"
    assert events[-1].type == "final"
    assert [event.seq for event in events] == list(range(1, len(events) + 1))
    assert _texts(events) == "Synthetic Name is not liable for indirect losses [1]."
    citation = next(event for event in events if event.type == "citation")
    assert citation.n == 1
    assert citation.chunkId == CHUNK1
    final = events[-1]
    assert final.outcome == "answered"
    assert final.usage is not None
    assert final.usage.tokensIn == 10
    assert final.usage.tokensOut == 5
    assert final.usage.model == "fake-model"

    record = state.audit.records[0]
    assert record.outcome == "ok"
    assert record.sources == [CHUNK1]
    assert record.tokens_in == 10
    assert record.tokens_out == 5
    assert record.rehydrated == 1
    assert record.unknown_keys == 0
    assert record.prompt_version == "answer-v1"
    assert state.usage.calls[0]["tokens_in"] == 10
    assert state.usage.calls[0]["tokens_out"] == 5
    assert state.stream.expired == 1


def test_retrieval_only_streams_citations_and_no_model() -> None:
    state = harness()

    _run(state, make_retrieval_only())

    events = _events(state)
    assert [event.type for event in events] == ["status", "citation", "final"]
    assert events[0].status == "retrieval_only"
    assert events[1].n == 1
    assert events[-1].outcome == "retrievalOnly"
    assert events[-1].usage is not None
    assert events[-1].usage.tokensIn == 0
    assert state.llm.calls == 0
    assert state.audit.records[0].sources == [CHUNK1]
    assert state.audit.records[0].tokens_in == 0


def test_a_denied_outcome_emits_only_a_final_event() -> None:
    state = harness()

    _run(state, make_denied())

    events = _events(state)
    assert [event.type for event in events] == ["final"]
    assert events[0].outcome == "denied"
    assert state.llm.calls == 0
    assert state.audit.records[0].outcome == "denied"
    assert state.audit.records[0].reason_code == "INJECTION_BLOCKED"


def test_an_insufficient_context_outcome_emits_only_a_final_event() -> None:
    state = harness()

    _run(state, make_insufficient())

    events = _events(state)
    assert [event.type for event in events] == ["final"]
    assert events[0].outcome == "insufficientContext"
    assert state.audit.records[0].outcome == "skipped"
    assert state.audit.records[0].reason_code == "NO_PASSAGES"


def test_a_cancel_before_generation_emits_a_cancelled_final() -> None:
    state = harness(stream=FakeStream(cancelled=True))

    _run(state)

    events = _events(state)
    assert [event.type for event in events] == ["final"]
    assert events[0].outcome == "cancelled"
    assert state.llm.calls == 0
    assert state.audit.records[0].outcome == "skipped"
    assert state.audit.records[0].reason_code == "CANCELLED"


def test_a_cancel_mid_generation_emits_a_cancelled_final() -> None:
    state = harness(llm=FakeLLM(cancel_on_chunk=1, chunk_size=5))

    _run(state)

    events = _events(state)
    assert events[0].type == "status"
    assert events[-1].type == "final"
    assert events[-1].outcome == "cancelled"
    assert state.audit.records[0].reason_code == "CANCELLED"


def test_a_permanent_llm_error_emits_an_error_event_and_failed_audit() -> None:
    state = harness(llm=FakeLLM(error=PermanentError(ErrorCode.CONFIGURATION, "bad")))

    _run(state)

    events = _events(state)
    assert [event.type for event in events] == ["status", "error"]
    assert events[-1].code == "CONFIGURATION"
    assert state.audit.records[0].outcome == "failed"
    assert state.audit.records[0].reason_code == "CONFIGURATION"
    assert state.stream.expired == 1


def test_a_permanent_low_tier_error_records_the_low_tier_model() -> None:
    state = harness(llm=FakeLLM(error=PermanentError(ErrorCode.CONFIGURATION, "bad")))

    _run(state, make_ready(riskTier="low"))

    record = state.audit.records[0]
    assert record.outcome == "failed"
    assert record.reason_code == "CONFIGURATION"
    assert record.model == "low-model"


def test_a_transient_llm_error_emits_an_error_and_propagates() -> None:
    state = harness(llm=FakeLLM(error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "down")))

    with pytest.raises(TransientError):
        _run(state)

    assert [event.type for event in _events(state)] == ["status", "error"]
    assert state.audit.records == []
    assert state.usage.calls == []
    assert state.stream.expired == 1


def test_an_unlisted_placeholder_is_rejected() -> None:
    state = harness(
        llm=FakeLLM(_payload(["<Person_99> is not liable [1]."], [1]), chunk_size=5),
    )

    _run(state)

    assert _events(state)[-1].outcome == "insufficientContext"
    assert state.audit.records[0].reason_code == "UNKNOWN_PLACEHOLDER"
    assert _texts(_events(state)) == ""


def test_an_answer_without_a_citation_is_rejected() -> None:
    state = harness(llm=FakeLLM(_payload(["No citation here."], [])))

    _run(state)

    assert _events(state)[-1].outcome == "insufficientContext"
    assert not [event for event in _events(state) if event.type == "citation"]
    assert state.audit.records[0].sources == []


def test_a_ready_message_without_a_prompt_is_permanent() -> None:
    state = harness()

    with pytest.raises(PermanentError) as raised:
        _run(state, make_ready(prompt=None))

    assert raised.value.code is ErrorCode.VALIDATION_FAILED
    assert state.stream.events == []


def test_a_missing_obo_token_is_invalid_token() -> None:
    state = harness()

    with pytest.raises(PermanentError) as raised:
        _run(state, bearer=None)

    assert raised.value.code is ErrorCode.INVALID_TOKEN
    assert state.stream.events == []


def test_a_token_for_another_user_is_forbidden() -> None:
    state = harness(verify=FakeVerify(make_claims(sub="someone-else")))

    with pytest.raises(PermanentError) as raised:
        _run(state)

    assert raised.value.code is ErrorCode.FORBIDDEN


def test_the_audit_record_has_no_prompt_or_answer_text() -> None:
    state = harness(llm=FakeLLM())

    _run(state)

    rendered = state.audit.records[0].model_dump_json()
    assert "liable" not in rendered
    assert "Synthetic Name" not in rendered
    assert "<Person_17>" not in rendered
    assert MSG_ID in rendered


def test_the_final_event_carries_the_context_builder_evaluation_flag() -> None:
    state = harness(llm=FakeLLM())

    _run(state, make_ready(evaluation=True))

    assert state.audit.records[0].evaluation is True


class BrokenCancelStream(FakeStream):
    async def is_cancelled(self, msg_id: str) -> bool:
        raise RuntimeError("the cancel probe is unavailable")


class BrokenExpiryStream(FakeStream):
    async def expire(self, msg_id: str) -> None:
        raise RuntimeError("the stream expiry is unavailable")


def test_a_cancel_probe_failure_does_not_stop_the_answer() -> None:
    state = harness(stream=BrokenCancelStream(), llm=FakeLLM())

    _run(state)

    events = _events(state)
    assert events[0].type == "status"
    assert events[0].status == "generating"
    assert events[-1].outcome == "answered"
    assert state.audit.records[0].outcome == "ok"


def test_a_stream_expiry_failure_after_the_final_does_not_fail_the_message() -> None:
    state = harness(stream=BrokenExpiryStream(), llm=FakeLLM())

    _run(state)

    events = _events(state)
    assert events[-1].type == "final"
    assert events[-1].outcome == "answered"
    assert state.audit.records[0].outcome == "ok"
    assert state.usage.calls
