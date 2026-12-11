from __future__ import annotations

import io
import json
import logging
from dataclasses import dataclass
from typing import Any

import pytest
from bff_fakes import MSG_ID

from rag.bff import main as main_module
from rag.commons.telemetry import JsonFormatter
from rag.contracts.dtos import ChunkPassage, QuestionAccepted


class StubService:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.rejected: list[dict[str, Any]] = []

    async def ask(self, request: Any, **kwargs: Any) -> QuestionAccepted:
        self.calls.append({"request": request, **kwargs})
        return QuestionAccepted(msgId=MSG_ID, streamUrl=f"/stream/{MSG_ID}")

    async def reject(self, **kwargs: Any) -> None:
        self.rejected.append(kwargs)


@dataclass
class FakeApplication:
    intake: StubService
    cors_allow_origin: str | None = None
    feedback: Any = None
    chunks: Any = None


class StubFeedback:
    def __init__(self) -> None:
        self.calls: list[Any] = []

    async def submit(self, request: Any, *, user_id: str) -> None:
        self.calls.append((request, user_id))


class StubChunks:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def get(self, chunk_id: str, user_id: str) -> ChunkPassage:
        self.calls.append((chunk_id, user_id))
        return ChunkPassage(
            chunkId=chunk_id,
            docId="doc-1",
            title="Liability",
            pageStart=1,
            pageEnd=1,
            text="The supplier is not liable for <Person_17>.",
        )


def _event() -> dict[str, Any]:
    return {
        "httpMethod": "POST",
        "resource": "/questions",
        "path": "/questions",
        "headers": {"Authorization": "Bearer caller-token"},
        "requestContext": {
            "requestId": "req-1",
            "authorizer": {"userId": "u-1017", "tenant": "acme", "scope": "chat"},
        },
        "body": json.dumps({"question": "A question?", "chatContext": []}),
        "isBase64Encoded": False,
    }


def _install(monkeypatch: pytest.MonkeyPatch, application: FakeApplication) -> None:
    monkeypatch.setattr(main_module, "_application", application)


def test_http_request_is_dispatched(monkeypatch: pytest.MonkeyPatch) -> None:
    service = StubService()
    _install(monkeypatch, FakeApplication(intake=service))

    response = main_module.lambda_handler(_event(), None)

    assert response["statusCode"] == 202
    assert json.loads(response["body"])["msgId"] == MSG_ID
    assert service.calls[0]["request"].question == "A question?"


def test_feedback_request_is_dispatched(monkeypatch: pytest.MonkeyPatch) -> None:
    feedback = StubFeedback()
    _install(monkeypatch, FakeApplication(intake=StubService(), feedback=feedback))
    event = _event()
    event["httpMethod"] = "POST"
    event["resource"] = "/feedback"
    event["path"] = "/feedback"
    event["queryStringParameters"] = None
    event["body"] = json.dumps({"msgId": "msg-1", "rating": "up"})

    response = main_module.lambda_handler(event, None)

    assert response["statusCode"] == 204
    assert len(feedback.calls) == 1
    assert feedback.calls[0][1] == "u-1017"


def test_chunk_request_is_dispatched(monkeypatch: pytest.MonkeyPatch) -> None:
    chunks = StubChunks()
    _install(monkeypatch, FakeApplication(intake=StubService(), chunks=chunks))
    event = _event()
    event["httpMethod"] = "GET"
    event["resource"] = "/chunks/{chunkId}"
    event["path"] = "/chunks/0000000000000001"
    event["pathParameters"] = {"chunkId": "0000000000000001"}
    event["queryStringParameters"] = None
    event["body"] = None

    response = main_module.lambda_handler(event, None)

    assert response["statusCode"] == 200
    assert json.loads(response["body"])["chunkId"] == "0000000000000001"
    assert chunks.calls == [("0000000000000001", "u-1017")]


def test_http_response_carries_the_configured_cors_origin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(
        monkeypatch,
        FakeApplication(intake=StubService(), cors_allow_origin="http://localhost:5173"),
    )

    response = main_module.lambda_handler(_event(), None)

    assert response["headers"]["Access-Control-Allow-Origin"] == "http://localhost:5173"


def test_non_mapping_event_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, FakeApplication(intake=StubService()))

    response = main_module.lambda_handler("not-an-event", None)

    assert response["statusCode"] == 400
    assert json.loads(response["body"])["errorCode"] == "VALIDATION_FAILED"


def test_request_logs_sanitise_the_route_label(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _install(monkeypatch, FakeApplication(intake=StubService()))
    event = _event()
    event["resource"] = "/questions\nFORGED line"

    with caplog.at_level(logging.INFO, logger=main_module.__name__):
        main_module.lambda_handler(event, None)

    assert "\nFORGED" not in caplog.text
    assert "FORGED_line" in caplog.text


def _json_log_for(monkeypatch: pytest.MonkeyPatch, event: dict[str, Any]) -> dict[str, Any]:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger(main_module.__name__)
    previous_level = logger.level
    previous_propagate = logger.propagate
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    try:
        main_module.lambda_handler(event, None)
    finally:
        logger.removeHandler(handler)
        logger.setLevel(previous_level)
        logger.propagate = previous_propagate
    return json.loads(stream.getvalue().strip().splitlines()[-1])


def test_http_log_carries_the_tenant_message_id_and_no_question(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(monkeypatch, FakeApplication(intake=StubService()))

    payload = _json_log_for(monkeypatch, _event())

    assert payload["stage"] == "intake"
    assert payload["tenant"] == "acme"
    assert payload["msgId"] == MSG_ID
    assert "question" not in payload
    assert "A question?" not in json.dumps(payload)
