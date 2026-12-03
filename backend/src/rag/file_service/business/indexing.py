"""Best-effort index refresh after an authoritative DynamoDB write.

DynamoDB remains the source of truth (plan step 8). If the index write fails,
the API still reports the authoritative result and a code-only warning is logged;
the next index write or a rebuild repairs the index. Logs carry ids and codes
only, never filenames or query text.
"""

from __future__ import annotations

import logging

from rag.commons.errors import AppError
from rag.file_service.models import DocumentRecord
from rag.file_service.repositories.file_index import FileIndexRepository

logger = logging.getLogger(__name__)


async def index_best_effort(
    file_index: FileIndexRepository,
    record: DocumentRecord,
) -> None:
    """Upsert ``record`` into the index, logging and swallowing index failures."""
    try:
        await file_index.index_document(record)
    except AppError as exc:
        logger.warning(
            "file index write failed doc_id=%s code=%s",
            record.doc_id,
            exc.code,
        )
    except Exception:  # the index is derived; never fail the authoritative write
        logger.warning("file index write failed doc_id=%s code=INTERNAL", record.doc_id)
