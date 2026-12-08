"""Parse the delivery on ``rag-indexing``.

The EventBridge rule targets the standard queue without an input transformer, so
the SQS body is the full EventBridge envelope and the ``detail`` member is the
``FileProcessedEvent``. A bare event body is accepted too, which keeps local
tests and manual redrives simple.
"""

from __future__ import annotations

import json
from typing import Any

from rag.commons.errors import ErrorCode, PermanentError
from rag.commons.messaging import MessageParseError
from rag.contracts.dtos import FileProcessedEvent

EVENT_SOURCE = "rag.ingestion"
EVENT_DETAIL_TYPE = "FileProcessed"


def parse_file_processed_event(body: str) -> FileProcessedEvent:
    payload = _load(body)
    if not isinstance(payload, dict):
        raise MessageParseError()

    detail = payload.get("detail")
    if detail is None:
        return _validate(payload)

    source = payload.get("source")
    if source is not None and source != EVENT_SOURCE:
        raise PermanentError(ErrorCode.VALIDATION_FAILED, "unexpected event source")
    detail_type = payload.get("detail-type")
    if detail_type is not None and detail_type != EVENT_DETAIL_TYPE:
        raise PermanentError(ErrorCode.VALIDATION_FAILED, "unexpected event type")
    return _validate(detail)


def _load(body: str) -> Any:
    try:
        return json.loads(body)
    except (TypeError, ValueError) as exc:
        raise MessageParseError(exc) from exc


def _validate(candidate: Any) -> FileProcessedEvent:
    try:
        return FileProcessedEvent.model_validate(candidate)
    except ValueError as exc:
        raise MessageParseError(exc) from exc
