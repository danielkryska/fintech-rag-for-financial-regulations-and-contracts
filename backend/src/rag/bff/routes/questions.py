from __future__ import annotations

import base64
import binascii
import logging
import re
from typing import Any

from pydantic import ValidationError

from rag.bff.business.intake import QuestionIntakeService
from rag.bff.events import QUESTIONS_ROUTE, ApiGatewayEvent
from rag.bff.routes.responses import error_response, json_response
from rag.commons.errors import AppError, ErrorCode, PermanentError, TransientError
from rag.contracts.dtos import QuestionRequest

logger = logging.getLogger(__name__)

_LOG_LABEL = re.compile(r"[^A-Za-z0-9/{}._-]+")
_MAX_LOG_LABEL = 120
_HTTP_ACCEPTED = 202
_QUESTIONS_ENDPOINT: tuple[str, str] = ("POST", QUESTIONS_ROUTE)


def _log_label(value: str) -> str:
    cleaned = _LOG_LABEL.sub("_", value)[:_MAX_LOG_LABEL]
    return cleaned or "-"


async def handle_http(
    event: dict[str, Any],
    service: QuestionIntakeService,
    *,
    allow_origin: str | None = None,
) -> dict[str, Any]:
    try:
        parsed = ApiGatewayEvent.model_validate(event)
    except ValidationError:
        return error_response(
            PermanentError(ErrorCode.VALIDATION_FAILED, "the request event is malformed"),
            allow_origin=allow_origin,
        )

    if (parsed.route_method(), parsed.route_resource()) != _QUESTIONS_ENDPOINT:
        return error_response(
            PermanentError(ErrorCode.NOT_FOUND, "the route was not found"),
            allow_origin=allow_origin,
        )
    user_id = parsed.authorizer_user_id()
    caller_token = parsed.caller_token()
    if not user_id or not caller_token:
        return error_response(
            PermanentError(ErrorCode.INVALID_TOKEN, "the request is not authenticated"),
            allow_origin=allow_origin,
        )
    tenant = parsed.authorizer_tenant() or "-"

    try:
        request = _parse_request(_decode_body(parsed))
        accepted = await service.ask(
            request,
            user_id=user_id,
            caller_token=caller_token,
            scope=parsed.authorizer_scope(),
        )
    except AppError as exc:
        await service.reject(user_id=user_id, tenant=tenant, reason_code=str(exc.code))
        logger.info(
            "question request failed method=%s resource=%s code=%s",
            _log_label(parsed.route_method()),
            _log_label(parsed.route_resource()),
            exc.code,
        )
        return error_response(exc, allow_origin=allow_origin)
    except Exception:  # fail closed; never log the question, body, or token
        await service.reject(user_id=user_id, tenant=tenant, reason_code="INTERNAL")
        logger.error("question request failed unexpectedly code=INTERNAL")
        return error_response(
            TransientError(ErrorCode.INTERNAL, "the request failed"),
            allow_origin=allow_origin,
        )
    return json_response(
        _HTTP_ACCEPTED,
        accepted.model_dump(mode="json"),
        allow_origin=allow_origin,
    )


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


def _parse_request(body: str | None) -> QuestionRequest:
    if body is None or not body.strip():
        raise PermanentError(ErrorCode.VALIDATION_FAILED, "the request body is required")
    try:
        return QuestionRequest.model_validate_json(body)
    except ValidationError as exc:
        raise PermanentError(
            ErrorCode.VALIDATION_FAILED,
            "the request body is invalid",
            cause=exc,
        ) from exc
