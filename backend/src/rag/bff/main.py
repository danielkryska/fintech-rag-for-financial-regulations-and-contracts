"""Representation: the Lambda entry point for the query BFF.

Handler contract for the infrastructure step:

    rag.bff.main.lambda_handler

Logs carry the route, status, latency, tenant, and message id only. The
question, chat context, request body, and both tokens are never logged.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import threading
import time
from collections.abc import Mapping
from typing import Any

from rag.bff.app import Application, build_application
from rag.bff.routes.dispatch import handle_http
from rag.bff.routes.responses import json_response
from rag.commons.settings import Settings
from rag.commons.telemetry import bind_log_fields, setup_logging

logger = logging.getLogger(__name__)

_LOG_LABEL = re.compile(r"[^A-Za-z0-9/{}._-]+")
_MAX_LOG_LABEL = 120

_application: Application | None = None
_application_lock = threading.Lock()


def build_from_settings(settings: Settings) -> Application:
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
    application = _get_application()
    return asyncio.run(_handle(event, application))


async def _handle(event: Any, application: Application) -> dict[str, Any]:
    if not isinstance(event, Mapping):
        return _malformed_response(application.cors_allow_origin)
    started = time.monotonic()
    with bind_log_fields(stage=_stage(event), tenant=_tenant(event)):
        response = await handle_http(
            dict(event),
            application,
            allow_origin=application.cors_allow_origin,
        )
        with bind_log_fields(**_accepted_log_fields(response)):
            logger.info(
                "http method=%s resource=%s status=%s request_id=%s latency_ms=%.2f",
                _log_label(_field(event, "httpMethod")),
                _log_label(_field(event, "resource") or _field(event, "path")),
                response.get("statusCode"),
                _log_label(_request_id(event)),
                (time.monotonic() - started) * 1000.0,
            )
    return response


def _stage(event: Mapping[str, Any]) -> str:
    resource = _field(event, "resource") or _field(event, "path")
    cleaned = resource.rstrip("/")
    if cleaned.endswith("/feedback"):
        return "feedback"
    if cleaned.startswith("/chunks"):
        return "chunk"
    return "intake"


def _tenant(event: Mapping[str, Any]) -> str | None:
    context = event.get("requestContext")
    if not isinstance(context, Mapping):
        return None
    authorizer = context.get("authorizer")
    if not isinstance(authorizer, Mapping):
        return None
    value = authorizer.get("tenant")
    return value if isinstance(value, str) and value else None


def _accepted_log_fields(response: Mapping[str, Any]) -> dict[str, Any]:
    body = response.get("body")
    if not isinstance(body, str):
        return {}
    try:
        payload: Any = json.loads(body)
    except ValueError:
        return {}
    if not isinstance(payload, dict):
        return {}
    msg_id = payload.get("msgId")
    return {"msgId": msg_id} if isinstance(msg_id, str) and msg_id else {}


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
    cleaned = _LOG_LABEL.sub("_", value)[:_MAX_LOG_LABEL]
    return cleaned or "-"


def _malformed_response(allow_origin: str | None) -> dict[str, Any]:
    logger.info("http method=- resource=- status=400 request_id=- latency_ms=0.00")
    return json_response(
        400,
        {"errorCode": "VALIDATION_FAILED"},
        allow_origin=allow_origin,
    )
