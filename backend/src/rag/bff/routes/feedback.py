from __future__ import annotations

import logging

from rag.bff.business.feedback import FeedbackService
from rag.bff.events import ApiGatewayEvent
from rag.bff.routes.body import decode_body, parse_model
from rag.bff.routes.responses import error_response, no_content_response
from rag.commons.errors import AppError, ErrorCode, PermanentError, TransientError
from rag.contracts.dtos import Feedback

logger = logging.getLogger(__name__)

FEEDBACK_ROUTE = "/feedback"


async def handle_feedback(
    event: ApiGatewayEvent,
    service: FeedbackService,
    *,
    allow_origin: str | None = None,
) -> dict[str, object]:
    user_id = event.authorizer_user_id()
    if not user_id:
        return error_response(
            PermanentError(ErrorCode.INVALID_TOKEN, "the request is not authenticated"),
            allow_origin=allow_origin,
        )
    try:
        request = parse_model(Feedback, decode_body(event))
        await service.submit(request, user_id=user_id)
    except AppError as exc:
        logger.info("feedback request failed code=%s", exc.code)
        return error_response(exc, allow_origin=allow_origin)
    except Exception:  # fail closed; never log the body or a free-text field
        logger.error("feedback request failed unexpectedly code=INTERNAL")
        return error_response(
            TransientError(ErrorCode.INTERNAL, "the request failed"),
            allow_origin=allow_origin,
        )
    return no_content_response(allow_origin=allow_origin)
