"""The Lambda handler serves API Gateway requests and the registration batch."""

from __future__ import annotations

import io
import json
import logging
from typing import Any

import pytest
from fakes import FakeApplication, FakeRegistration, registration_body

from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.commons.telemetry import JsonFormatter
from rag.file_service import main as main_module
from rag.file_service.business.dispatch import HandlerResult


class StubDispatcher:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    async def handle(self, **kwargs: object) -> HandlerResult:
        self.calls.append(kwargs)
        return HandlerResult(200, {"status": "handled"})


def _http_event() -> dict[str, object]:
    return {
        "httpMethod": "GET",
        "resource": "/documents",
        "path": "/documents",
        "queryStringParameters": {"q": "policy"},
        "requestContext": {
            "requestId": "req-1",
            "authorizer": {"userId": "u-rita"},
        },
        "body": None,
        "isBase64Encoded": False,
    }


def _sqs_event(*bodies: str) -> dict[str, object]:
    return {
        "Records": [
            {
                "messageId": f"msg-{index}",
                "receiptHandle": f"rh-{index}",
                "body": body,
                "attributes": {"ApproximateReceiveCount": "1"},
                "messageAttributes": {},
            }
            for index, body in enumerate(bodies)
        ]
    }


def _install(monkeypatch: pytest.MonkeyPatch, application: FakeApplication) -> None:
    monkeypatch.setattr(main_module, "_application", application)


def test_http_request_is_dispatched(monkeypatch: pytest.MonkeyPatch) -> None:
    dispatcher = StubDispatcher()
    _install(monkeypatch, FakeApplication(dispatcher=dispatcher))

    response = main_module.lambda_handler(_http_event(), None)

    assert response["statusCode"] == 200
    assert json.loads(response["body"]) == {"status": "handled"}
    assert dispatcher.calls[0]["method"] == "GET"
    assert dispatcher.calls[0]["resource"] == "/documents"
    assert dispatcher.calls[0]["query"] == {"q": "policy"}
    assert dispatcher.calls[0]["user_id"] == "u-rita"


def test_http_response_carries_the_configured_cors_origin(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install(
        monkeypatch,
        FakeApplication(
            dispatcher=StubDispatcher(),
            cors_allow_origin="http://localhost:5173",
        ),
    )

    response = main_module.lambda_handler(_http_event(), None)

    assert response["headers"]["Access-Control-Allow-Origin"] == "http://localhost:5173"


def test_request_logs_sanitise_the_route_label(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    _install(monkeypatch, FakeApplication(dispatcher=StubDispatcher()))
    event = _http_event()
    event["resource"] = "/documents\nFORGED line"

    with caplog.at_level(logging.INFO, logger=main_module.__name__):
        main_module.lambda_handler(event, None)

    assert "\nFORGED" not in caplog.text
    assert "FORGED_line" in caplog.text


def test_non_mapping_event_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, FakeApplication(dispatcher=StubDispatcher()))

    response = main_module.lambda_handler("not-an-event", None)

    assert response["statusCode"] == 400
    assert json.loads(response["body"])["errorCode"] == "VALIDATION_FAILED"


def test_sqs_batch_runs_the_registration_consumer(monkeypatch: pytest.MonkeyPatch) -> None:
    registration = FakeRegistration()
    _install(monkeypatch, FakeApplication(dispatcher=StubDispatcher(), registration=registration))
    body = registration_body("raw/acme/doc-1/1/policy.pdf")

    response = main_module.lambda_handler(_sqs_event(body), None)

    assert response == {}
    assert len(registration.messages) == 1
    assert registration.messages[0].message_id == "msg-0"
    assert registration.messages[0].body == body


def test_transient_registration_failure_is_reported_for_retry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registration = FakeRegistration(error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "down"))
    _install(monkeypatch, FakeApplication(dispatcher=StubDispatcher(), registration=registration))

    response = main_module.lambda_handler(
        _sqs_event(registration_body("raw/acme/doc-1/1/policy.pdf")),
        None,
    )

    assert response == {"batchItemFailures": [{"itemIdentifier": "msg-0"}]}


def test_permanent_registration_failure_is_acknowledged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    registration = FakeRegistration(error=PermanentError(ErrorCode.NOT_FOUND, "missing"))
    _install(monkeypatch, FakeApplication(dispatcher=StubDispatcher(), registration=registration))

    response = main_module.lambda_handler(
        _sqs_event(registration_body("raw/acme/doc-1/1/policy.pdf")),
        None,
    )

    assert response == {}


def test_unexpected_registration_failure_is_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    registration = FakeRegistration(error=RuntimeError("boom"))
    _install(monkeypatch, FakeApplication(dispatcher=StubDispatcher(), registration=registration))

    response = main_module.lambda_handler(
        _sqs_event(registration_body("raw/acme/doc-1/1/policy.pdf")),
        None,
    )

    assert response == {"batchItemFailures": [{"itemIdentifier": "msg-0"}]}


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


def test_http_log_carries_document_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    _install(monkeypatch, FakeApplication(dispatcher=StubDispatcher()))
    event = _http_event()
    event["httpMethod"] = "POST"
    event["resource"] = "/documents"
    event["path"] = "/documents"
    event["queryStringParameters"] = None
    event["body"] = json.dumps({"filename": "policy.pdf", "sizeBytes": 100})
    event["isBase64Encoded"] = False
    event["requestContext"]["authorizer"]["tenant"] = "acme"

    payload = _json_log_for(monkeypatch, event)

    assert payload["stage"] == "upload"
    assert payload["tenant"] == "acme"
    assert payload["docName"] == "policy.pdf"
    assert payload["sizeBytes"] == 100


def test_sqs_log_carries_registration_metadata(monkeypatch: pytest.MonkeyPatch) -> None:
    registration = FakeRegistration()
    _install(monkeypatch, FakeApplication(dispatcher=StubDispatcher(), registration=registration))

    payload = _json_log_for(
        monkeypatch,
        _sqs_event(registration_body("raw/acme/doc-1/1/policy.pdf", size=100)),
    )

    assert payload["stage"] == "registration"
    assert payload["docId"] == "doc-1"
    assert payload["tenant"] == "acme"
    assert payload["docName"] == "policy.pdf"
    assert payload["sizeBytes"] == 100
