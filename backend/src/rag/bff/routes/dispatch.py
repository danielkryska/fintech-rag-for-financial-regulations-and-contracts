"""Representation: route an API Gateway request to the question or feedback handler."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from rag.bff.app import Application
from rag.bff.events import ApiGatewayEvent
from rag.bff.routes.chunks import CHUNK_ROUTE, handle_chunk
from rag.bff.routes.feedback import FEEDBACK_ROUTE, handle_feedback
from rag.bff.routes.questions import handle_http as handle_question_http
from rag.bff.routes.responses import error_response
from rag.commons.errors import ErrorCode, PermanentError


async def handle_http(
    event: dict[str, Any],
    application: Application,
    *,
    allow_origin: str | None = None,
) -> dict[str, Any]:
    try:
        parsed = ApiGatewayEvent.model_validate(event)
    except ValidationError:
        return await handle_question_http(
            event,
            application.intake,
            allow_origin=allow_origin,
        )
    if (parsed.route_method(), parsed.route_resource()) == ("POST", FEEDBACK_ROUTE):
        if application.feedback is None:
            return error_response(
                PermanentError(ErrorCode.NOT_FOUND, "the route was not found"),
                allow_origin=allow_origin,
            )
        return await handle_feedback(parsed, application.feedback, allow_origin=allow_origin)
    if (parsed.route_method(), parsed.route_resource()) == ("GET", CHUNK_ROUTE):
        if application.chunks is None:
            return error_response(
                PermanentError(ErrorCode.NOT_FOUND, "the route was not found"),
                allow_origin=allow_origin,
            )
        return await handle_chunk(parsed, application.chunks, allow_origin=allow_origin)
    return await handle_question_http(
        event,
        application.intake,
        allow_origin=allow_origin,
    )
