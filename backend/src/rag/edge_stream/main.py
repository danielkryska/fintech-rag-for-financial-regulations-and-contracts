"""Representation: the ASGI app for the edge stream.

Routes: ``GET /stream/{msgId}`` (SSE) and ``POST /stream/{msgId}/cancel``.
The app is stateless; the SSE response relays the Valkey stream entries. Logs
carry the route, status, and message id only, never a token or answer text.
"""

from __future__ import annotations

import logging
import re
import threading
from typing import Any

import uvicorn

from rag.commons.errors import AppError, ErrorCode
from rag.commons.settings import Settings
from rag.commons.telemetry import setup_logging
from rag.edge_stream.app import Application, build_application

logger = logging.getLogger(__name__)

_STREAM_PATH = re.compile(r"^/stream/([^/]+)$")
_CANCEL_PATH = re.compile(r"^/stream/([^/]+)/cancel$")
_LOG_LABEL = re.compile(r"[^A-Za-z0-9/{}._-]+")
_MAX_LOG_LABEL = 120
_JSON_CONTENT_TYPE = "application/json"
_SSE_CONTENT_TYPE = "text/event-stream"
_CORS_METHODS = "GET, POST, OPTIONS"
_CORS_HEADERS = "Authorization, Last-Event-ID, Content-Type"
_CORS_MAX_AGE = "600"

_application: Application | None = None
_application_lock = threading.Lock()


def build_from_settings(settings: Settings) -> Application:
    setup_logging(settings.log_level, json_output=True)
    return build_application(settings)


def _get_application() -> Application:
    global _application  # noqa: PLW0603 - one lazy singleton per warm task
    if _application is None:
        with _application_lock:
            if _application is None:
                _application = build_from_settings(Settings.from_env())
    return _application


async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
    if scope.get("type") != "http":
        return
    application = _get_application()
    method = str(scope.get("method", "")).upper()
    path = str(scope.get("path", ""))
    stream_match = _STREAM_PATH.match(path)
    cancel_match = _CANCEL_PATH.match(path)
    cors_origin = _cors_origin(application, _header(scope, "origin"))
    status = 404
    msg_id = "-"
    try:
        if method == "OPTIONS":
            status = 204
            await _preflight(send, cors_origin)
        elif method == "GET" and stream_match is not None:
            msg_id = stream_match.group(1)
            status = await _serve_stream(application, scope, send, msg_id, cors_origin)
        elif method == "POST" and cancel_match is not None:
            msg_id = cancel_match.group(1)
            status = await _serve_cancel(application, scope, send, msg_id, cors_origin)
        else:
            await _json_response(send, 404, ErrorCode.NOT_FOUND, cors_origin=cors_origin)
    finally:
        logger.info(
            "edge method=%s path=%s status=%s msg_id=%s",
            method,
            _label(path),
            status,
            _label(msg_id),
        )


def _cors_origin(application: Application, origin: str | None) -> str | None:
    allowed = application.cors_allow_origin
    if not allowed or not origin:
        return None
    return origin if origin == allowed else None


async def _preflight(send: Any, cors_origin: str | None) -> None:
    headers: list[tuple[bytes, bytes]] = [
        (b"content-length", b"0"),
        (b"vary", b"Origin"),
    ]
    if cors_origin:
        headers.extend(
            [
                (b"access-control-allow-origin", cors_origin.encode("ascii")),
                (b"access-control-allow-methods", _CORS_METHODS.encode("ascii")),
                (b"access-control-allow-headers", _CORS_HEADERS.encode("ascii")),
                (b"access-control-max-age", _CORS_MAX_AGE.encode("ascii")),
            ]
        )
    await send({"type": "http.response.start", "status": 204, "headers": headers})
    await send({"type": "http.response.body", "body": b"", "more_body": False})


async def _serve_stream(
    application: Application,
    scope: dict[str, Any],
    send: Any,
    msg_id: str,
    cors_origin: str | None,
) -> int:
    token = _bearer(_header(scope, "authorization"))
    if token is None:
        await _json_response(send, 401, ErrorCode.INVALID_TOKEN, cors_origin=cors_origin)
        return 401
    try:
        session = await application.service.prepare(
            msg_id,
            token,
            _header(scope, "last-event-id"),
        )
    except AppError as exc:
        status = _status_for(exc)
        await _json_response(send, status, exc.code, cors_origin=cors_origin)
        return status
    await send(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": _headers(_SSE_CONTENT_TYPE, cache=False, cors_origin=cors_origin),
        }
    )
    async for frame in application.service.frames(session):
        await send(
            {
                "type": "http.response.body",
                "body": frame.encode("utf-8"),
                "more_body": True,
            }
        )
    await send({"type": "http.response.body", "body": b"", "more_body": False})
    return 200


async def _serve_cancel(
    application: Application,
    scope: dict[str, Any],
    send: Any,
    msg_id: str,
    cors_origin: str | None,
) -> int:
    token = _bearer(_header(scope, "authorization"))
    if token is None:
        await _json_response(send, 401, ErrorCode.INVALID_TOKEN, cors_origin=cors_origin)
        return 401
    try:
        await application.service.cancel(msg_id, token)
    except AppError as exc:
        status = _status_for(exc)
        await _json_response(send, status, exc.code, cors_origin=cors_origin)
        return status
    await send(
        {
            "type": "http.response.start",
            "status": 202,
            "headers": _headers(
                _JSON_CONTENT_TYPE,
                cache=False,
                length=0,
                cors_origin=cors_origin,
            ),
        }
    )
    await send({"type": "http.response.body", "body": b"", "more_body": False})
    return 202


async def _json_response(
    send: Any,
    status: int,
    code: ErrorCode,
    *,
    cors_origin: str | None = None,
) -> None:
    body = f'{{"errorCode":"{code}"}}'.encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": _headers(
                _JSON_CONTENT_TYPE,
                cache=False,
                length=len(body),
                cors_origin=cors_origin,
            ),
        }
    )
    await send({"type": "http.response.body", "body": body, "more_body": False})


def _headers(
    content_type: str,
    *,
    cache: bool,
    length: int | None = None,
    cors_origin: str | None = None,
) -> list[tuple[bytes, bytes]]:
    headers: list[tuple[bytes, bytes]] = [
        (b"content-type", content_type.encode("ascii")),
    ]
    if not cache:
        headers.append((b"cache-control", b"no-cache"))
        headers.append((b"x-accel-buffering", b"no"))
    if length is not None:
        headers.append((b"content-length", str(length).encode("ascii")))
    if cors_origin:
        headers.append((b"access-control-allow-origin", cors_origin.encode("ascii")))
        headers.append((b"vary", b"Origin"))
    return headers


def _header(scope: dict[str, Any], name: str) -> str | None:
    wanted = name.encode("ascii")
    headers = scope.get("headers")
    if not isinstance(headers, list):
        return None
    for key, value in headers:
        if not isinstance(key, (bytes, bytearray)) or not isinstance(value, (bytes, bytearray)):
            continue
        if bytes(key).lower() == wanted:
            return bytes(value).decode("latin-1")
    return None


def _bearer(value: str | None) -> str | None:
    if value is None:
        return None
    scheme, _, token = value.partition(" ")
    if scheme.casefold() != "bearer" or not token:
        return None
    return token.strip() or None


def _status_for(error: AppError) -> int:
    return {
        ErrorCode.INVALID_TOKEN: 401,
        ErrorCode.FORBIDDEN: 403,
        ErrorCode.NOT_FOUND: 404,
        ErrorCode.VALIDATION_FAILED: 400,
        ErrorCode.DEPENDENCY_UNAVAILABLE: 503,
        ErrorCode.TIMEOUT: 503,
        ErrorCode.THROTTLED: 429,
    }.get(error.code, 500)


def _label(value: str) -> str:
    cleaned = _LOG_LABEL.sub("_", value)[:_MAX_LOG_LABEL]
    return cleaned or "-"


def main() -> None:
    uvicorn.run(app, host="0.0.0.0", port=8080)  # noqa: S104 - container listener


if __name__ == "__main__":
    main()
