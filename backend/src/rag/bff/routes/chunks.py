from __future__ import annotations

import logging
import re

from rag.bff.business.chunks import ChunkService
from rag.bff.events import CHUNK_RESOURCE, ApiGatewayEvent
from rag.bff.routes.responses import error_response, json_response
from rag.commons.errors import AppError, ErrorCode, PermanentError, TransientError

logger = logging.getLogger(__name__)

CHUNK_ROUTE = CHUNK_RESOURCE
_CHUNK_ID = re.compile(r"^[a-f0-9]{16}$")
_HTTP_OK = 200


async def handle_chunk(
    event: ApiGatewayEvent,
    service: ChunkService,
    *,
    allow_origin: str | None = None,
) -> dict[str, object]:
    user_id = event.authorizer_user_id()
    if not user_id:
        return error_response(
            PermanentError(ErrorCode.INVALID_TOKEN, "the request is not authenticated"),
            allow_origin=allow_origin,
        )
    chunk_id = event.chunk_id()
    if not chunk_id or not _CHUNK_ID.match(chunk_id):
        return error_response(
            PermanentError(ErrorCode.NOT_FOUND, "the chunk was not found"),
            allow_origin=allow_origin,
        )
    try:
        passage = await service.get(chunk_id, user_id)
    except AppError as exc:
        logger.info("chunk request failed code=%s", exc.code)
        return error_response(exc, allow_origin=allow_origin)
    except Exception:  # fail closed; never log the chunk text
        logger.error("chunk request failed unexpectedly code=INTERNAL")
        return error_response(
            TransientError(ErrorCode.INTERNAL, "the request failed"),
            allow_origin=allow_origin,
        )
    return json_response(
        _HTTP_OK,
        passage.model_dump(mode="json"),
        allow_origin=allow_origin,
    )
