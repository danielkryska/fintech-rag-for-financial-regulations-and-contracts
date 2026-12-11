"""HTTP status mapping for :class:`~rag.commons.errors.AppError`.

Responses carry a stable ``errorCode`` only; the message, request body, token,
and question never enter a response.
"""

from __future__ import annotations

import json
from typing import Any

from rag.commons.errors import AppError, ErrorCode

_JSON_CONTENT_TYPE = "application/json"

_STATUS_BY_CODE: dict[ErrorCode, int] = {
    ErrorCode.INVALID_TOKEN: 401,
    ErrorCode.FORBIDDEN: 403,
    ErrorCode.ENTITLEMENT_MISSING: 403,
    ErrorCode.VALIDATION_FAILED: 400,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.CONFLICT: 409,
    ErrorCode.THROTTLED: 429,
    ErrorCode.DEPENDENCY_UNAVAILABLE: 503,
    ErrorCode.TIMEOUT: 503,
    ErrorCode.CONFIGURATION: 500,
    ErrorCode.INTERNAL: 500,
}


def status_for(error: AppError) -> int:
    return _STATUS_BY_CODE.get(error.code, 500)


def json_response(
    status_code: int,
    body: dict[str, Any],
    *,
    allow_origin: str | None = None,
) -> dict[str, Any]:
    headers = {"Content-Type": _JSON_CONTENT_TYPE}
    if allow_origin:
        headers["Access-Control-Allow-Origin"] = allow_origin
    return {
        "statusCode": status_code,
        "headers": headers,
        "body": json.dumps(body, separators=(",", ":"), default=str),
    }


def error_response(error: AppError, *, allow_origin: str | None = None) -> dict[str, Any]:
    return json_response(
        status_for(error),
        {"errorCode": str(error.code)},
        allow_origin=allow_origin,
    )


def no_content_response(*, allow_origin: str | None = None) -> dict[str, Any]:
    headers: dict[str, str] = {}
    if allow_origin:
        headers["Access-Control-Allow-Origin"] = allow_origin
    return {"statusCode": 204, "headers": headers, "body": ""}
