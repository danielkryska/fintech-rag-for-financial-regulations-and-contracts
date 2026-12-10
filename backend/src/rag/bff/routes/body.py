"""Body decoding shared by the BFF routes."""

from __future__ import annotations

import base64
import binascii

from pydantic import BaseModel, ValidationError

from rag.bff.events import ApiGatewayEvent
from rag.commons.errors import ErrorCode, PermanentError


def decode_body(event: ApiGatewayEvent) -> str | None:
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


def parse_model[ModelT: BaseModel](model: type[ModelT], body: str | None) -> ModelT:
    if body is None or not body.strip():
        raise PermanentError(ErrorCode.VALIDATION_FAILED, "the request body is required")
    try:
        return model.model_validate_json(body)
    except ValidationError as exc:
        raise PermanentError(
            ErrorCode.VALIDATION_FAILED,
            "the request body is invalid",
            cause=exc,
        ) from exc
