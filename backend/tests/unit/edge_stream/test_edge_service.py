from __future__ import annotations

import asyncio

import pytest
from edge_fakes import (
    MSG_ID,
    TENANT,
    USER_ID,
    FakeQuestions,
    FakeQuota,
    FakeStream,
    FakeVerify,
    event,
    harness,
    make_claims,
    question,
)

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.edge_stream.business.models import StreamSession


def _run(coro):
    return asyncio.run(coro)


def _frames(state, session: StreamSession) -> list[str]:
    return _run(_collect_frames(state, session))


async def _collect_frames(state, session: StreamSession) -> list[str]:
    return [frame async for frame in state.service.frames(session)]


def _session(**overrides) -> StreamSession:
    values = {
        "msg_id": MSG_ID,
        "tenant": TENANT,
        "user_id": USER_ID,
        "last_id": "0-0",
        "budget_notice": False,
    }
    values.update(overrides)
    return StreamSession(**values)


def test_prepare_allows_the_asker_and_writes_the_open_audit() -> None:
    state = harness()

    session = _run(state.service.prepare(MSG_ID, "token", None))

    assert session.msg_id == MSG_ID
    assert session.tenant == TENANT
    assert session.user_id == USER_ID
    assert session.last_id == "0-0"
    assert session.budget_notice is False
    assert state.quota.calls == [(TENANT, USER_ID)]
    assert state.stream.pings == 1
    kinds = [kind for _, kind in state.audit.entries]
    assert kinds == ["open"]


def test_prepare_uses_a_valid_last_event_id() -> None:
    state = harness()

    session = _run(state.service.prepare(MSG_ID, "token", "1730000000000-0"))

    assert session.last_id == "1730000000000-0"


def test_prepare_ignores_a_malformed_last_event_id() -> None:
    state = harness()

    session = _run(state.service.prepare(MSG_ID, "token", "not-an-id"))

    assert session.last_id == "0-0"


def test_a_missing_question_is_404() -> None:
    state = harness(questions=FakeQuestions(record=None))
    state.questions.record = None

    with pytest.raises(PermanentError) as raised:
        _run(state.service.prepare(MSG_ID, "token", None))

    assert raised.value.code is ErrorCode.NOT_FOUND
    assert state.stream.pings == 0


def test_another_users_question_is_404() -> None:
    state = harness(questions=FakeQuestions(question(user_id="someone-else")))

    with pytest.raises(PermanentError) as raised:
        _run(state.service.prepare(MSG_ID, "token", None))

    assert raised.value.code is ErrorCode.NOT_FOUND


def test_a_tenant_mismatch_is_404() -> None:
    state = harness(questions=FakeQuestions(question(tenant="other-tenant")))

    with pytest.raises(PermanentError) as raised:
        _run(state.service.prepare(MSG_ID, "token", None))

    assert raised.value.code is ErrorCode.NOT_FOUND


def test_quota_exhaustion_marks_the_stream_and_audits() -> None:
    final = event(2, "final", outcome="answered").model_dump_json()
    state = harness(
        quota=FakeQuota("exhausted"),
        stream=FakeStream([[("2-0", final)]]),
    )

    session = _run(state.service.prepare(MSG_ID, "token", None))
    frames = _frames(state, session)

    assert session.budget_notice is True
    assert "budget_exhausted" in frames[0]
    kinds = [kind for _, kind in state.audit.entries]
    assert kinds[:2] == ["quota_budget_exhausted", "open"]


def test_a_budget_notice_and_a_seq_one_final_are_both_relayed() -> None:
    final = event(1, "final", outcome="insufficientContext").model_dump_json()
    state = harness(
        quota=FakeQuota("exhausted"),
        stream=FakeStream([[("1-0", final)]]),
    )

    session = _run(state.service.prepare(MSG_ID, "token", None))
    frames = _frames(state, session)

    assert "budget_exhausted" in frames[0]
    assert any("event: final" in frame and "insufficientContext" in frame for frame in frames)


def test_quota_unavailability_streams_anyway_with_an_audit() -> None:
    state = harness(quota=FakeQuota(error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "down")))

    session = _run(state.service.prepare(MSG_ID, "token", None))

    assert session.budget_notice is False
    kinds = [kind for _, kind in state.audit.entries]
    assert kinds == ["quota_unavailable", "open"]


def test_frames_replay_and_close_after_final() -> None:
    batches = [
        [
            ("1-0", event(1, "status", status="generating").model_dump_json()),
            ("2-0", event(2, "token", text="Hello").model_dump_json()),
        ],
        [("3-0", event(3, "final", outcome="answered").model_dump_json())],
    ]
    state = harness(stream=FakeStream(batches))

    frames = _frames(state, _session())

    assert "id: 1-0" in frames[0]
    assert "event: status" in frames[0]
    assert "id: 2-0" in frames[1]
    assert "event: final" in frames[2]
    assert frames[2].endswith("\n\n")
    close, kind = state.audit.entries[-1]
    assert kind == "close"
    assert close.outcome == "ok"
    assert close.counts["events"] == 3


def test_a_reconnect_resumes_after_the_last_event_id() -> None:
    final = event(3, "final", outcome="answered").model_dump_json()
    state = harness(stream=FakeStream([[("3-0", final)]]))

    frames = _frames(state, _session(last_id="2-0"))

    assert state.stream.reads[0] == (MSG_ID, "2-0", 15_000)
    assert len(frames) == 1
    assert "id: 3-0" in frames[0]
    assert "id: 2-0" not in frames[0]


def test_frames_drop_a_duplicate_sequence_number() -> None:
    first = event(1, "status", status="generating").model_dump_json()
    batches = [
        [("1-0", first), ("1-1", first)],
        [("2-0", event(2, "final", outcome="answered").model_dump_json())],
    ]
    state = harness(stream=FakeStream(batches))

    frames = _frames(state, _session())

    status_frames = [frame for frame in frames if "event: status" in frame]
    assert len(status_frames) == 1


def test_a_stream_store_failure_after_start_emits_an_error_frame() -> None:
    state = harness(
        stream=FakeStream(read_error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "down"))
    )

    frames = _frames(state, _session())

    assert "event: error" in frames[0]
    assert "STREAM_UNAVAILABLE" in frames[0]
    close, _ = state.audit.entries[-1]
    assert close.outcome == "failed"
    assert close.reason_code == "STREAM_UNAVAILABLE"


def test_the_idle_timeout_closes_the_stream() -> None:
    clock = _Clock([0.0, 31.0])
    state = harness(clock=clock)

    frames = _frames(state, _session())

    assert frames == []
    close, kind = state.audit.entries[-1]
    assert kind == "close"
    assert close.outcome == "skipped"
    assert close.reason_code == "IDLE_TIMEOUT"


def test_a_keepalive_is_sent_while_waiting() -> None:
    clock = _Clock([0.0, 11.0, 12.0])
    final = event(1, "final", outcome="answered").model_dump_json()
    state = harness(stream=FakeStream([[], [("1-0", final)]]), clock=clock)

    frames = _frames(state, _session())

    assert frames[0] == ": keepalive\n\n"
    assert "event: final" in frames[1]


def test_cancel_sets_the_key_and_audits() -> None:
    state = harness()

    _run(state.service.cancel(MSG_ID, "token"))

    assert state.stream.cancels == [(MSG_ID, 3_600)]
    entry, kind = state.audit.entries[-1]
    assert kind == "cancel"
    assert entry.counts == {"cancel": 1}


def test_cancel_for_another_user_is_404() -> None:
    state = harness(verify=FakeVerify(make_claims(sub="someone-else")))

    with pytest.raises(PermanentError) as raised:
        _run(state.service.cancel(MSG_ID, "token"))

    assert raised.value.code is ErrorCode.NOT_FOUND
    assert state.stream.cancels == []


class _Clock:
    def __init__(self, values: list[float]) -> None:
        self.values = list(values)

    def __call__(self) -> float:
        return self.values.pop(0) if self.values else 10_000.0
