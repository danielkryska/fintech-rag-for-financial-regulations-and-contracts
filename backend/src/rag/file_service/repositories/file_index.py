"""Repository seam for the ``rag-files`` name index.

Step 8 owns the OpenSearch ``rag-files`` index and replaces :meth:`search` with
a ``multi_match`` query over ``filename`` with mandatory tenant/ACL/status
filters. Step 7 implements the DynamoDB filter/list path and calls this seam only
when the caller supplies ``q``. The index is never a source of truth: results
are re-read from DynamoDB and filtered again before they leave the service.
"""

from __future__ import annotations

from rag.commons.errors import ErrorCode, PermanentError
from rag.contracts.dtos import DocumentStatus


class FileIndexRepository:
    """Name-search seam; the concrete OpenSearch implementation lands in step 8."""

    async def search(
        self,
        *,
        filename_query: str,
        tenant: str,
        acl_groups: frozenset[str],
        status: DocumentStatus | None,
    ) -> tuple[str, ...]:
        """Return candidate ``docId`` values matching the file-name query."""
        raise PermanentError(
            ErrorCode.CONFIGURATION,
            "the file name index is not configured",
        )
