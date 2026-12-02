"""Representation: the Lambda entry point for the file service.

One warm process serves both event sources: API Gateway proxy requests for the
files routes and the ``rag-file-reg`` SQS batch. Handler contract for the
infrastructure step:

    rag.file_service.main.lambda_handler

Logs carry ids, counts, and codes only; the token, request body, and filenames
are never logged.
"""

from __future__ import annotations

import asyncio
import logging
import re
import threading
import time
from collections.abc import Mapping
from typing import Any

from rag.commons.errors import AppError
from rag.commons.messaging import IncomingMessage
from rag.commons.settings import Settings
from rag.commons.telemetry import setup_logging
from rag.file_service.app import Application, build_application
from rag.file_service.events import is_sqs_event
from rag.file_service.routes.documents import handle_http
from rag.file_service.routes.responses import json_response

logger = logging.getLogger(__name__)

_LOG_LABEL = re.compile(r"[^A-Za-z0-9/{}._-]+")
_MAX_LOG_LABEL = 120

_application: Application | None = None
_application_lock = threading.Lock()


def build_from_settings(settings: Settings) -> Application:
    """Build the application and configure logging; used by the handler and tests."""
    setup_logging(settings.log_level)
    return build_application(settings)


def _get_application() -> Application:
    global _application  # noqa: PLW0603 - one lazy singleton per warm Lambda
    if _application is None:
        with _application_lock:
            if _application is None:
                _application = build_from_settings(Settings.from_env())
    return _application


def lambda_handler(event: Any, context: Any) -> dict[str, Any]:
    """Serve one API Gateway request or one SQS batch."""
    application = _get_application()
    return asyncio.run(_handle(event, application))


async def _handle(event: Any, application: Application) -> dict[str, Any]:
    if is_sqs_event(event):
        return await _handle_sqs(event, application)
    if not isinstance(event, Mapping):
        return _malformed_response(application.cors_allow_origin)
    return await _handle_http(dict(event), application)


async def _handle_http(
    event: dict[str, Any],
    application: Application,
) -> dict[str, Any]:
    started = time.monotonic()
    response = await handle_http(
        event,
        application.dispatcher,
        allow_origin=application.cors_allow_origin,
    )
    logger.info(
        "http method=%s resource=%s status=%s request_id=%s latency_ms=%.2f",
        _log_label(_field(event, "httpMethod")),
        _log_label(_field(event, "resource") or _field(event, "path")),
        response.get("statusCode"),
        _log_label(_request_id(event)),
        (time.monotonic() - started) * 1000.0,
    )
    return response


async def _handle_sqs(
    event: Mapping[str, Any],
    application: Application,
) -> dict[str, Any]:
    failures: list[dict[str, str]] = []
    records = event.get("Records")
    raw_records = records if isinstance(records, list) else []
    for raw in raw_records:
        if not isinstance(raw, Mapping):
            continue
        message = _incoming_message(raw)
        started = time.monotonic()
        try:
            await application.registration.handle_message(message)
        except AppError as exc:
            outcome = "retry" if exc.is_transient else "ack"
            logger.info(
                "registration message_id=%s outcome=%s code=%s latency_ms=%.2f",
                message.message_id,
                outcome,
                exc.code,
                (time.monotonic() - started) * 1000.0,
            )
            if exc.is_transient:
                failures.append({"itemIdentifier": message.message_id})
        except Exception:  # an unexpected failure is retried, then redriven to the DLQ
            logger.error(
                "registration message_id=%s outcome=retry code=INTERNAL latency_ms=%.2f",
                message.message_id,
                (time.monotonic() - started) * 1000.0,
            )
            failures.append({"itemIdentifier": message.message_id})
        else:
            logger.info(
                "registration message_id=%s outcome=ok latency_ms=%.2f",
                message.message_id,
                (time.monotonic() - started) * 1000.0,
            )
    return {"batchItemFailures": failures} if failures else {}


def _incoming_message(record: Mapping[str, Any]) -> IncomingMessage:
    attributes: dict[str, str] = {}
    message_attributes = record.get("messageAttributes")
    if isinstance(message_attributes, Mapping):
        for name, entry in message_attributes.items():
            if not isinstance(entry, Mapping):
                continue
            value = entry.get("stringValue")
            if value is None:
                value = entry.get("binaryValue")
            if value is not None:
                attributes[str(name)] = str(value)
    receive_count = 1
    sqs_attributes = record.get("attributes")
    if isinstance(sqs_attributes, Mapping):
        raw_count = sqs_attributes.get("ApproximateReceiveCount")
        if isinstance(raw_count, (str, int)):
            try:
                receive_count = max(int(raw_count), 1)
            except (TypeError, ValueError):
                receive_count = 1
    return IncomingMessage(
        message_id=str(record.get("messageId", "")),
        receipt_handle=str(record.get("receiptHandle", "")),
        body=str(record.get("body", "")),
        attributes=attributes,
        receive_count=receive_count,
    )


def _request_id(event: Mapping[str, Any]) -> str:
    context = event.get("requestContext")
    if isinstance(context, Mapping):
        value = context.get("requestId")
        if isinstance(value, str) and value:
            return value
    return "-"


def _field(event: Mapping[str, Any], name: str) -> str:
    value = event.get(name)
    return str(value) if isinstance(value, str) and value else "-"


def _log_label(value: str) -> str:
    """Keep a route/method/request-id label log-safe."""
    cleaned = _LOG_LABEL.sub("_", value)[:_MAX_LOG_LABEL]
    return cleaned or "-"


def _malformed_response(allow_origin: str | None) -> dict[str, Any]:
    logger.info("http method=- resource=- status=400 request_id=- latency_ms=0.00")
    return json_response(
        400,
        {"errorCode": "VALIDATION_FAILED"},
        allow_origin=allow_origin,
    )
