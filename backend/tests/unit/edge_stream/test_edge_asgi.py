from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any

import pytest
from edge_fakes import MSG_ID

from rag.commons.errors import ErrorCode, PermanentError
from rag.edge_stream import main as main_module


class FakeService:
    def __init__(
        self,
        *,
        prepare_error: Exception | None = None,
        cancel_error: Exception | None = None,
        frames: list[str] | None = None,
    ) -> None:
        self.prepare_error = prepare_error
        self.cancel_error = cancel_error
        self.frame_list = list(frames or ["event: final\ndata: {}\n\n"])
        self.prepared: list[tuple[str, str, str | None]] = []
        self.cancelled: list[tuple[str, str]] = []

    async def prepare(self, msg_id: str, token: str, last_event_id: str | None) -> Any:
        self.prepared.append((msg_id, token, last_event_id))
        if self.prepare_error is not None:
            raise self.prepare_error
        return object()

    async def frames(self, session: Any):
        for frame in self.frame_list:
            yield frame

    async def cancel(self, msg_id: str, token: str) -> None:
        self.cancelled.append((msg_id, token))
        if self.cancel_error is not None:
            raise self.cancel_error


@dataclass
class FakeApplication:
    service: FakeService
    cors_allow_origin: str | None = None


ALLOWED_ORIGIN = "http://localhost:5173"


def _scope(
    method: str,
    path: str,
    *,
    authorization: str | None = "Bearer token",
    last_event_id: str | None = None,
    origin: str | None = None,
) -> dict[str, Any]:
    headers: list[tuple[bytes, bytes]] = []
    if authorization is not None:
        headers.append((b"authorization", authorization.encode()))
    if last_event_id is not None:
        headers.append((b"last-event-id", last_event_id.encode()))
    if origin is not None:
        headers.append((b"origin", origin.encode()))
    return {"type": "http", "method": method, "path": path, "headers": headers}


def _call(
    monkeypatch: pytest.MonkeyPatch,
    scope: dict[str, Any],
    service: FakeService,
    *,
    cors_allow_origin: str | None = None,
) -> list[dict[str, Any]]:
    monkeypatch.setattr(
        main_module,
        "_application",
        FakeApplication(service, cors_allow_origin=cors_allow_origin),
    )
    messages: list[dict[str, Any]] = []

    async def send(message: dict[str, Any]) -> None:
        messages.append(message)

    asyncio.run(main_module.app(scope, None, send))
    return messages


def _header(messages: list[dict[str, Any]], name: bytes) -> bytes | None:
    for key, value in messages[0].get("headers", []):
        if key == name:
            return value
    return None


def test_get_stream_starts_sse_and_relays_frames(monkeypatch) -> None:
    service = FakeService(frames=["event: token\ndata: {}\n\n"])

    messages = _call(
        monkeypatch,
        _scope("GET", f"/stream/{MSG_ID}", last_event_id="1-0"),
        service,
    )

    assert messages[0]["type"] == "http.response.start"
    assert messages[0]["status"] == 200
    assert (b"content-type", b"text/event-stream") in messages[0]["headers"]
    assert messages[1]["body"] == b"event: token\ndata: {}\n\n"
    assert messages[1]["more_body"] is True
    assert messages[-1] == {"type": "http.response.body", "body": b"", "more_body": False}
    assert service.prepared == [(MSG_ID, "token", "1-0")]


def test_get_stream_without_a_bearer_is_401(monkeypatch) -> None:
    messages = _call(
        monkeypatch,
        _scope("GET", f"/stream/{MSG_ID}", authorization=None),
        FakeService(),
    )

    assert messages[0]["status"] == 401
    assert json.loads(messages[1]["body"])["errorCode"] == "INVALID_TOKEN"


def test_get_stream_for_another_user_is_404(monkeypatch) -> None:
    service = FakeService(prepare_error=PermanentError(ErrorCode.NOT_FOUND, "missing"))

    messages = _call(monkeypatch, _scope("GET", f"/stream/{MSG_ID}"), service)

    assert messages[0]["status"] == 404
    assert json.loads(messages[1]["body"])["errorCode"] == "NOT_FOUND"


def test_post_cancel_returns_202(monkeypatch) -> None:
    service = FakeService()

    messages = _call(monkeypatch, _scope("POST", f"/stream/{MSG_ID}/cancel"), service)

    assert messages[0]["status"] == 202
    assert service.cancelled == [(MSG_ID, "token")]


def test_post_cancel_for_another_user_is_404(monkeypatch) -> None:
    service = FakeService(cancel_error=PermanentError(ErrorCode.NOT_FOUND, "missing"))

    messages = _call(monkeypatch, _scope("POST", f"/stream/{MSG_ID}/cancel"), service)

    assert messages[0]["status"] == 404


def test_an_unknown_route_is_404(monkeypatch) -> None:
    messages = _call(monkeypatch, _scope("GET", "/nope"), FakeService())

    assert messages[0]["status"] == 404
    assert json.loads(messages[1]["body"])["errorCode"] == "NOT_FOUND"


def test_preflight_returns_204_with_the_allowed_origin_and_headers(monkeypatch) -> None:
    messages = _call(
        monkeypatch,
        _scope("OPTIONS", f"/stream/{MSG_ID}", origin=ALLOWED_ORIGIN),
        FakeService(),
        cors_allow_origin=ALLOWED_ORIGIN,
    )

    assert messages[0]["status"] == 204
    assert _header(messages, b"access-control-allow-origin") == ALLOWED_ORIGIN.encode()
    assert b"GET" in (_header(messages, b"access-control-allow-methods") or b"")
    assert b"POST" in (_header(messages, b"access-control-allow-methods") or b"")
    assert b"OPTIONS" in (_header(messages, b"access-control-allow-methods") or b"")
    assert b"Authorization" in (_header(messages, b"access-control-allow-headers") or b"")
    assert b"Last-Event-ID" in (_header(messages, b"access-control-allow-headers") or b"")
    assert b"Content-Type" in (_header(messages, b"access-control-allow-headers") or b"")


def test_preflight_for_a_disallowed_origin_has_no_allow_header(monkeypatch) -> None:
    messages = _call(
        monkeypatch,
        _scope("OPTIONS", f"/stream/{MSG_ID}", origin="http://evil.test"),
        FakeService(),
        cors_allow_origin=ALLOWED_ORIGIN,
    )

    assert messages[0]["status"] == 204
    assert _header(messages, b"access-control-allow-origin") is None


def test_preflight_without_an_origin_has_no_allow_header(monkeypatch) -> None:
    messages = _call(
        monkeypatch,
        _scope("OPTIONS", f"/stream/{MSG_ID}"),
        FakeService(),
        cors_allow_origin=ALLOWED_ORIGIN,
    )

    assert messages[0]["status"] == 204
    assert _header(messages, b"access-control-allow-origin") is None


def test_get_from_the_allowed_origin_carries_the_header(monkeypatch) -> None:
    messages = _call(
        monkeypatch,
        _scope("GET", f"/stream/{MSG_ID}", origin=ALLOWED_ORIGIN),
        FakeService(),
        cors_allow_origin=ALLOWED_ORIGIN,
    )

    assert messages[0]["status"] == 200
    assert _header(messages, b"access-control-allow-origin") == ALLOWED_ORIGIN.encode()


def test_get_from_a_disallowed_origin_has_no_allow_header(monkeypatch) -> None:
    messages = _call(
        monkeypatch,
        _scope("GET", f"/stream/{MSG_ID}", origin="http://evil.test"),
        FakeService(),
        cors_allow_origin=ALLOWED_ORIGIN,
    )

    assert messages[0]["status"] == 200
    assert _header(messages, b"access-control-allow-origin") is None


def test_cancel_from_the_allowed_origin_carries_the_header(monkeypatch) -> None:
    messages = _call(
        monkeypatch,
        _scope("POST", f"/stream/{MSG_ID}/cancel", origin=ALLOWED_ORIGIN),
        FakeService(),
        cors_allow_origin=ALLOWED_ORIGIN,
    )

    assert messages[0]["status"] == 202
    assert _header(messages, b"access-control-allow-origin") == ALLOWED_ORIGIN.encode()


def test_an_unset_cors_setting_sends_no_allow_header(monkeypatch) -> None:
    messages = _call(
        monkeypatch,
        _scope("GET", f"/stream/{MSG_ID}", origin=ALLOWED_ORIGIN),
        FakeService(),
        cors_allow_origin=None,
    )

    assert messages[0]["status"] == 200
    assert _header(messages, b"access-control-allow-origin") is None
