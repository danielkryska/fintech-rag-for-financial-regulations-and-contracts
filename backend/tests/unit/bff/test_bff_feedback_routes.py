from __future__ import annotations

import asyncio
import base64
import json
from dataclasses import dataclass
from typing import Any

from bff_fakes import MSG_ID

from rag.bff.routes.dispatch import handle_http
from rag.commons.errors import ErrorCode, PermanentError, TransientError


class StubFeedback:
    def __init__(self, *, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[dict[str, Any]] = []

    async def submit(self, request: Any, *, user_id: str) -> None:
        self.calls.append({"request": request, "user_id": user_id})
        if self.error is not None:
            raise self.error


@dataclass
class FakeApplication:
    intake: Any = None
    feedback: StubFeedback | None = None
    cors_allow_origin: str | None = None


def _event(
    *,
    method: str = "POST",
    resource: str = "/feedback",
    body: dict[str, Any] | None = None,
    user_id: str | None = "u-1017",
    base64_encoded: bool = False,
) -> dict[str, Any]:
    request_context: dict[str, Any] = {"requestId": "req-1"}
    if user_id is not None:
        request_context["authorizer"] = {"userId": user_id, "tenant": "acme"}
    payload = body if body is not None else {"msgId": MSG_ID, "rating": "up"}
    raw = json.dumps(payload).encode("utf-8")
    encoded = base64.b64encode(raw).decode("ascii") if base64_encoded else raw.decode()
    return {
        "httpMethod": method,
        "resource": resource,
        "path": resource,
        "headers": {"Authorization": "Bearer caller-token"},
        "requestContext": request_context,
        "body": encoded,
        "isBase64Encoded": base64_encoded,
    }


def _call(
    event: dict[str, Any],
    service: StubFeedback,
) -> tuple[int, dict[str, Any]]:
    response = asyncio.run(handle_http(event, FakeApplication(feedback=service)))
    body = json.loads(response["body"]) if response["body"] else {}
    return response["statusCode"], body


def test_feedback_returns_204_and_calls_the_service() -> None:
    service = StubFeedback()

    status, body = _call(_event(), service)

    assert status == 204
    assert body == {}
    assert service.calls[0]["user_id"] == "u-1017"
    assert service.calls[0]["request"].rating == "up"


def test_feedback_accepts_a_base64_body() -> None:
    service = StubFeedback()

    status, _ = _call(_event(base64_encoded=True), service)

    assert status == 204


def test_feedback_without_an_authorizer_is_401() -> None:
    status, body = _call(_event(user_id=None), StubFeedback())

    assert status == 401
    assert body["errorCode"] == "INVALID_TOKEN"


def test_a_down_rating_without_a_reason_is_400() -> None:
    service = StubFeedback(error=PermanentError(ErrorCode.VALIDATION_FAILED, "reason"))
    status, body = _call(
        _event(body={"msgId": MSG_ID, "rating": "down"}),
        service,
    )

    assert status == 400
    assert body["errorCode"] == "VALIDATION_FAILED"


def test_free_text_is_rejected_by_the_contract() -> None:
    service = StubFeedback()

    status, body = _call(
        _event(body={"msgId": MSG_ID, "rating": "up", "comment": "wrong clause"}),
        service,
    )

    assert status == 400
    assert body["errorCode"] == "VALIDATION_FAILED"
    assert service.calls == []


def test_an_invalid_rating_is_rejected_by_the_contract() -> None:
    status, body = _call(
        _event(body={"msgId": MSG_ID, "rating": "sideways"}),
        StubFeedback(),
    )

    assert status == 400
    assert body["errorCode"] == "VALIDATION_FAILED"


def test_rating_another_users_message_is_404() -> None:
    service = StubFeedback(error=PermanentError(ErrorCode.NOT_FOUND, "missing"))

    status, body = _call(_event(), service)

    assert status == 404
    assert body["errorCode"] == "NOT_FOUND"


def test_a_dependency_failure_is_503() -> None:
    service = StubFeedback(error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "down"))

    status, body = _call(_event(), service)

    assert status == 503
    assert body["errorCode"] == "DEPENDENCY_UNAVAILABLE"
