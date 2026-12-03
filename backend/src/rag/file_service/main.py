"""Representation: the Lambda entry point for the file service.

One warm process serves both event sources: API Gateway proxy requests for the
files routes and the ``rag-file-reg`` SQS batch. Handler contract for the
infrastructure step:

    rag.file_service.main.lambda_handler

Logs carry document metadata (ids, names, sizes, tenant, stage) and codes only;
the token, request body, and document content are never logged. The metadata is
bound at this handler boundary and rendered by the shared JSON formatter.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import logging
import re
import threading
import time
from collections.abc import Mapping
from typing import Any

from rag.commons.errors import AppError
from rag.commons.messaging import IncomingMessage
from rag.commons.settings import Settings
from rag.commons.telemetry import bind_log_fields, document_log_fields, setup_logging
from rag.file_service.app import Application, build_application
from rag.file_service.business.presign import parse_object_key
from rag.file_service.events import RegistrationEvent, is_sqs_event
from rag.file_service.routes.documents import handle_http
from rag.file_service.routes.responses import json_response

logger = logging.getLogger(__name__)

_LOG_LABEL = re.compile(r"[^A-Za-z0-9/{}._-]+")
_MAX_LOG_LABEL = 120
_DOCUMENT_ITEM_SEGMENTS = 2

_application: Application | None = None
_application_lock = threading.Lock()


def build_from_settings(settings: Settings) -> Application:
    """Build the application and configure logging; used by the handler and tests."""
    setup_logging(settings.log_level, json_output=True)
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
    with bind_log_fields(**_http_log_fields(event)):
        response = await handle_http(
            event,
            application.dispatcher,
            allow_origin=application.cors_allow_origin,
        )
        with bind_log_fields(**_response_log_fields(response)):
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
        with bind_log_fields(**_registration_log_fields(message)):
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


def _http_log_fields(event: Mapping[str, Any]) -> dict[str, Any]:
    """Minimal document metadata for one API Gateway request; never the body."""
    method = _log_label(_field(event, "httpMethod")).upper()
    doc_id = _doc_id(event)
    fields = document_log_fields(
        stage=_http_stage(method, doc_id),
        doc_id=doc_id,
        tenant=_tenant(event),
    )
    if method == "POST":
        fields.update(_upload_log_fields(event))
    return fields


def _http_stage(method: str, doc_id: str | None) -> str:
    if method == "POST":
        return "upload"
    if method == "GET":
        return "get" if doc_id else "list"
    if method == "PATCH":
        return "update"
    if method == "DELETE":
        return "archive"
    return "http"


def _doc_id(event: Mapping[str, Any]) -> str | None:
    parameters = event.get("pathParameters")
    if isinstance(parameters, Mapping):
        value = parameters.get("docId")
        if isinstance(value, str) and value:
            return value
    path = event.get("path")
    if isinstance(path, str):
        segments = [part for part in path.split("/") if part]
        if len(segments) == _DOCUMENT_ITEM_SEGMENTS and segments[0] == "documents":
            return segments[1]
    return None


def _tenant(event: Mapping[str, Any]) -> str | None:
    """The tenant label from the authorizer context; used only as log metadata."""
    context = event.get("requestContext")
    if not isinstance(context, Mapping):
        return None
    authorizer = context.get("authorizer")
    if not isinstance(authorizer, Mapping):
        return None
    value = authorizer.get("tenant")
    return value if isinstance(value, str) and value else None


def _upload_log_fields(event: Mapping[str, Any]) -> dict[str, Any]:
    """Read only the upload metadata keys from the request body for logging."""
    body = _json_object(event)
    fields: dict[str, Any] = {}
    filename = body.get("filename")
    if isinstance(filename, str) and filename:
        fields["docName"] = filename[:255]
    size = body.get("sizeBytes")
    if isinstance(size, int) and not isinstance(size, bool):
        fields["sizeBytes"] = size
    return fields


def _json_object(event: Mapping[str, Any]) -> dict[str, Any]:
    body = event.get("body")
    if not isinstance(body, str):
        return {}
    if event.get("isBase64Encoded") is True:
        try:
            body = base64.b64decode(body, validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError):
            return {}
    try:
        payload: Any = json.loads(body)
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


def _response_log_fields(response: Mapping[str, Any]) -> dict[str, Any]:
    """Enrich the completion log with the metadata the route returned."""
    body = response.get("body")
    if not isinstance(body, str):
        return {}
    try:
        payload: Any = json.loads(body)
    except ValueError:
        return {}
    if not isinstance(payload, dict):
        return {}
    doc_id = payload.get("docId")
    if not isinstance(doc_id, str) or not doc_id:
        return {}
    filename = payload.get("filename")
    size = payload.get("sizeBytes")
    tenant = payload.get("tenant")
    return document_log_fields(
        doc_id=doc_id,
        doc_name=filename if isinstance(filename, str) else None,
        size_bytes=size if isinstance(size, int) and not isinstance(size, bool) else None,
        tenant=tenant if isinstance(tenant, str) else None,
    )


def _registration_log_fields(message: IncomingMessage) -> dict[str, Any]:
    """Metadata from the registration message key; parsing here is best-effort."""
    try:
        event = message.parse_body(RegistrationEvent)
    except Exception:  # metadata logging must never change the message outcome
        return document_log_fields(stage="registration")
    key = event.object_key()
    target = parse_object_key(key) if key else None
    if target is None:
        return document_log_fields(stage="registration")
    return document_log_fields(
        stage="registration",
        doc_id=target.doc_id,
        doc_name=target.filename,
        size_bytes=event.object_size(),
        tenant=target.tenant,
    )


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
