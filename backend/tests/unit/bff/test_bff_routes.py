from __future__ import annotations

import asyncio
import base64
import json
from typing import Any

from bff_fakes import MSG_ID

from rag.bff.routes.questions import handle_http
from rag.commons.errors import ErrorCode, PermanentError, TransientError
from rag.contracts.dtos import QuestionAccepted


class StubService:
    def __init__(self, *, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[dict[str, Any]] = []
        self.rejected: list[dict[str, Any]] = []

    async def ask(self, request: Any, **kwargs: Any) -> QuestionAccepted:
        self.calls.append({"request": request, **kwargs})
        if self.error is not None:
            raise self.error
        return QuestionAccepted(msgId=MSG_ID, streamUrl=f"/stream/{MSG_ID}")

    async def reject(self, **kwargs: Any) -> None:
        self.rejected.append(kwargs)


def _event(  # noqa: PLR0913 - a test helper mirroring the proxy event shape
    *,
    method: str = "POST",
    resource: str = "/questions",
    body: dict[str, Any] | None = None,
    user_id: str | None = "u-1017",
    bearer: str | None = "caller-token",
    base64_encoded: bool = False,
) -> dict[str, Any]:
    request_context: dict[str, Any] = {"requestId": "req-1"}
    if user_id is not None:
        request_context["authorizer"] = {
            "userId": user_id,
            "tenant": "acme",
            "scope": "chat",
        }
    headers: dict[str, str] = {}
    if bearer is not None:
        headers["Authorization"] = f"Bearer {bearer}"
    payload = body if body is not None else {"question": "A question?", "chatContext": []}
    raw = json.dumps(payload).encode("utf-8")
    encoded = base64.b64encode(raw).decode("ascii") if base64_encoded else raw.decode()
    return {
        "httpMethod": method,
        "resource": resource,
        "path": resource,
        "headers": headers,
        "requestContext": request_context,
        "body": encoded,
        "isBase64Encoded": base64_encoded,
    }


def _call(event: dict[str, Any], service: StubService) -> tuple[int, dict[str, Any]]:
    response = asyncio.run(handle_http(event, service))
    return response["statusCode"], json.loads(response["body"])


def test_post_questions_returns_202_and_the_stream_url() -> None:
    service = StubService()

    status, body = _call(_event(), service)

    assert status == 202
    assert body == {"msgId": MSG_ID, "streamUrl": f"/stream/{MSG_ID}"}
    assert service.calls[0]["user_id"] == "u-1017"
    assert service.calls[0]["caller_token"] == "caller-token"
    assert service.calls[0]["scope"] == "chat"


def test_the_body_is_parsed_into_the_question_contract() -> None:
    service = StubService()

    _call(_event(body={"question": "Q?", "chatContext": [], "fileIds": ["doc-1"]}), service)

    request = service.calls[0]["request"]
    assert request.question == "Q?"
    assert request.fileIds == ["doc-1"]


def test_an_unknown_route_is_404() -> None:
    status, body = _call(_event(resource="/answers"), StubService())

    assert status == 404
    assert body["errorCode"] == "NOT_FOUND"


def test_a_missing_authorizer_is_401() -> None:
    status, body = _call(_event(user_id=None), StubService())

    assert status == 401
    assert body["errorCode"] == "INVALID_TOKEN"


def test_a_missing_bearer_token_is_401() -> None:
    status, body = _call(_event(bearer=None), StubService())

    assert status == 401
    assert body["errorCode"] == "INVALID_TOKEN"


def _assert_rejected(service: StubService, reason_code: str) -> None:
    assert service.rejected == [{"user_id": "u-1017", "tenant": "acme", "reason_code": reason_code}]


def test_an_invalid_body_is_400_without_echoing_it() -> None:
    service = StubService()

    status, body = _call(_event(body={"question": "x" * 2001, "chatContext": []}), service)

    assert status == 400
    assert body == {"errorCode": "VALIDATION_FAILED"}
    _assert_rejected(service, "VALIDATION_FAILED")


def test_a_missing_body_is_400() -> None:
    service = StubService()
    event = _event()
    event["body"] = None

    status, body = _call(event, service)

    assert status == 400
    assert body == {"errorCode": "VALIDATION_FAILED"}
    _assert_rejected(service, "VALIDATION_FAILED")


def test_a_malformed_proxy_event_is_400() -> None:
    status, body = _call({"headers": "not-a-mapping"}, StubService())

    assert status == 400
    assert body == {"errorCode": "VALIDATION_FAILED"}


def test_invalid_base64_is_400() -> None:
    service = StubService()
    event = _event()
    event["body"] = "%%%not-base64%%%"
    event["isBase64Encoded"] = True

    status, body = _call(event, service)

    assert status == 400
    assert body == {"errorCode": "VALIDATION_FAILED"}
    _assert_rejected(service, "VALIDATION_FAILED")


def test_a_base64_body_is_accepted() -> None:
    service = StubService()

    status, _ = _call(_event(base64_encoded=True), service)

    assert status == 202
    assert service.calls[0]["request"].question == "A question?"


def test_a_missing_entitlement_maps_to_403_and_is_audited() -> None:
    service = StubService(error=PermanentError(ErrorCode.ENTITLEMENT_MISSING, "no groups"))

    status, body = _call(_event(), service)

    assert status == 403
    assert body["errorCode"] == "ENTITLEMENT_MISSING"
    _assert_rejected(service, "ENTITLEMENT_MISSING")


def test_a_token_exchange_or_queue_failure_maps_to_503_and_is_audited() -> None:
    service = StubService(error=TransientError(ErrorCode.DEPENDENCY_UNAVAILABLE, "down"))

    status, body = _call(_event(), service)

    assert status == 503
    assert body["errorCode"] == "DEPENDENCY_UNAVAILABLE"
    _assert_rejected(service, "DEPENDENCY_UNAVAILABLE")


def test_an_unexpected_failure_maps_to_500_without_echoing_it() -> None:
    service = StubService(error=RuntimeError("boom"))

    status, body = _call(_event(), service)

    assert status == 500
    assert body == {"errorCode": "INTERNAL"}
    _assert_rejected(service, "INTERNAL")
