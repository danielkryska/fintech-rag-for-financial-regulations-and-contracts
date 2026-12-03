"""Representation: the ``routes/documents.py`` handler for the files routes.

Parses the API Gateway proxy event, delegates to the request dispatcher, and maps
errors to HTTP status. ``GET /health`` needs no authorization.
"""

from __future__ import annotations

import base64
import binascii
import logging
import re
from typing import Any

from pydantic import ValidationError

from rag.commons.errors import AppError, ErrorCode, PermanentError
from rag.file_service.business.dispatch import RequestDispatcher
from rag.file_service.events import ApiGatewayEvent
from rag.file_service.routes.responses import error_response, json_response

logger = logging.getLogger(__name__)

_LOG_LABEL = re.compile(r"[^A-Za-z0-9/{}._-]+")
_MAX_LOG_LABEL = 120


def _log_label(value: str) -> str:
    """Keep a route/method label log-safe; never echo arbitrary request text."""
    cleaned = _LOG_LABEL.sub("_", value)[:_MAX_LOG_LABEL]
    return cleaned or "-"


async def handle_http(
    event: dict[str, Any],
    dispatcher: RequestDispatcher,
    *,
    allow_origin: str | None = None,
) -> dict[str, Any]:
    """Translate one API Gateway request into a Lambda-proxy response."""
    try:
        parsed = ApiGatewayEvent.model_validate(event)
    except ValidationError:
        return error_response(
            PermanentError(ErrorCode.VALIDATION_FAILED, "the request event is malformed"),
            allow_origin=allow_origin,
        )

    try:
        result = await dispatcher.handle(
            method=parsed.route_method(),
            resource=parsed.route_resource(),
            doc_id=parsed.doc_id(),
            query=parsed.query_parameters(),
            user_id=parsed.authorizer_user_id(),
            body=_decode_body(parsed),
        )
    except AppError as exc:
        logger.info(
            "file request failed method=%s resource=%s code=%s",
            _log_label(parsed.route_method()),
            _log_label(parsed.route_resource()),
            exc.code,
        )
        return error_response(exc, allow_origin=allow_origin)
    except Exception:  # fail closed; never log the payload or a traceback with inputs
        logger.error("file request failed unexpectedly code=INTERNAL")
        return error_response(
            PermanentError(ErrorCode.INTERNAL, "the request failed"),
            allow_origin=allow_origin,
        )
    return json_response(result.status_code, result.body, allow_origin=allow_origin)


def _decode_body(event: ApiGatewayEvent) -> str | None:
    if event.body is None:
        return None
    if not event.is_base64_encoded:
        return event.body
    try:
        return base64.b64decode(event.body, validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError) as exc:
        raise PermanentError(
            ErrorCode.VALIDATION_FAILED,
            "the request body is not valid UTF-8 JSON",
            cause=exc,
        ) from exc
