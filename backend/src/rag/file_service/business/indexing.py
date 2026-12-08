from __future__ import annotations

import logging

from rag.commons.errors import AppError
from rag.file_service.models import DocumentRecord
from rag.file_service.repositories.file_index import FileIndexRepository

logger = logging.getLogger(__name__)


def processed_manifest_key(tenant: str, doc_id: str, version: int) -> str:
    return f"processed/{tenant}/{doc_id}/v{version}/manifest.json"


async def index_best_effort(
    file_index: FileIndexRepository,
    record: DocumentRecord,
) -> None:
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
