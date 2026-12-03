"""Representation: the Lambda entry point for the API Gateway REQUEST authorizer.

One warm process builds one ``AuthorizerService`` (and its 60 s bounded result
cache) lazily from the environment. Any failure is a generic Deny policy; the
token and decoder errors are never logged or echoed to the caller.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Mapping
from typing import Any

from pydantic import ValidationError

from rag.authorizer.cache import ResultCache
from rag.authorizer.events import AuthorizerEvent
from rag.authorizer.policy import build_allow, build_deny
from rag.authorizer.repositories import JwksRepository
from rag.authorizer.service import (
    DEFAULT_AZP_ALLOWLIST,
    AuthorizerConfig,
    AuthorizerService,
)
from rag.commons.auth import AuthService
from rag.commons.errors import AppError, ErrorCode
from rag.commons.settings import Settings
from rag.commons.telemetry import bind_log_fields, document_log_fields, setup_logging

logger = logging.getLogger(__name__)

RESULT_CACHE_SECONDS = 60.0
RESULT_CACHE_MAX_ENTRIES = 1024
_DOCUMENT_ITEM_SEGMENTS = 2

_service: AuthorizerService | None = None
_service_lock = threading.Lock()


def build_service(settings: Settings) -> AuthorizerService:
    """Build the process-wide authorizer, reusing the commons JWT verifier."""
    setup_logging(settings.log_level, json_output=True)
    azp_allowlist = settings.oidc_azp_allowlist or DEFAULT_AZP_ALLOWLIST
    return AuthorizerService(
        AuthService(
            settings,
            jwks_client=JwksRepository(
                settings.jwks_url,
                lifespan=settings.oidc_jwks_cache_seconds,
            ),
        ),
        AuthorizerConfig(azp_allowlist=azp_allowlist),
        cache=ResultCache(
            ttl_seconds=RESULT_CACHE_SECONDS,
            max_entries=RESULT_CACHE_MAX_ENTRIES,
        ),
    )


def _get_service() -> AuthorizerService:
    global _service  # noqa: PLW0603 - one lazy singleton per warm Lambda
    if _service is None:
        with _service_lock:
            if _service is None:
                _service = build_service(Settings.from_env())
    return _service


def lambda_handler(event: Any, context: Any) -> dict[str, Any]:
    """Authenticate the request and return an API Gateway IAM policy."""
    started = time.monotonic()
    request_id = _request_id(event)
    method_arn = _method_arn(event)
    with bind_log_fields(**_authorizer_log_fields(event)):
        try:
            parsed = AuthorizerEvent.model_validate(event)
        except ValidationError:
            _log_decision("deny", "-", ErrorCode.VALIDATION_FAILED, request_id, started)
            return build_deny(method_arn)

        try:
            decision = _get_service().authorize(parsed)
        except AppError as exc:
            _log_decision("deny", _route_label(parsed), exc.code, request_id, started)
            return build_deny(parsed.method_arn)
        except Exception:  # fail closed on any unexpected authorizer failure
            _log_decision("deny", _route_label(parsed), ErrorCode.INTERNAL, request_id, started)
            return build_deny(parsed.method_arn)

        tenant = decision.caller.tenant if decision.caller is not None else None
        with bind_log_fields(tenant=tenant):
            _log_decision(
                "allow" if decision.allowed else "deny",
                _route_label(parsed),
                decision.reason,
                request_id,
                started,
            )
        if decision.allowed and decision.caller is not None:
            return build_allow(decision.caller, parsed.method_arn)
        return build_deny(parsed.method_arn)


def _authorizer_log_fields(event: Any) -> dict[str, Any]:
    """Only the document id and stage are knowable before token verification."""
    return document_log_fields(stage="authorizer", doc_id=_doc_id(event))


def _doc_id(event: Any) -> str | None:
    if not isinstance(event, Mapping):
        return None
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


def _method_arn(event: Any) -> str:
    if isinstance(event, Mapping):
        value = event.get("methodArn") or event.get("method_arn")
        if isinstance(value, str) and value:
            return value
    return "*"


def _request_id(event: Any) -> str:
    if isinstance(event, Mapping):
        context = event.get("requestContext")
        if isinstance(context, Mapping):
            value = context.get("requestId")
            if isinstance(value, str) and value:
                return value
    return "-"


def _route_label(event: AuthorizerEvent) -> str:
    route = event.route()
    if route is None:
        return "-"
    method, resource = route
    return f"{method} {resource}"


def _log_decision(
    decision: str,
    route: str,
    reason: ErrorCode | None,
    request_id: str,
    started: float,
) -> None:
    latency_ms = (time.monotonic() - started) * 1000.0
    # Structured fields only: never the token, the Authorization header, or a
    # claims dump. The JSON formatter renders these as one CloudWatch line.
    logger.info(
        "authorizer decision",
        extra={
            "event": "authorizer_decision",
            "decision": decision,
            "route": route,
            "reason": reason.value if reason else "OK",
            "request_id": request_id,
            "latency_ms": round(latency_ms, 2),
        },
    )
