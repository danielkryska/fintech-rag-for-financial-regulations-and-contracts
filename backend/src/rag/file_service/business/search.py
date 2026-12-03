"""Pure visibility filter and the name-search seam call (``Name search builder``).

Every path that returns rows applies tenant, ACL-group, status, and archive
filters, even after an index lookup: the index is a candidate generator, never an
authority.
"""

from __future__ import annotations

from collections.abc import Iterable

from rag.commons.auth import Entitlements
from rag.contracts.dtos import DocumentStatus
from rag.file_service.models import DocumentRecord


def filter_visible(
    records: Iterable[DocumentRecord],
    *,
    entitlements: Entitlements,
    status: DocumentStatus | None = None,
    include_archived: bool = False,
) -> list[DocumentRecord]:
    """Return records the caller may see, failing closed on every mismatch."""
    visible: list[DocumentRecord] = []
    for record in records:
        if record.tenant != entitlements.tenant:
            continue
        if record.archived and not include_archived:
            continue
        if status is not None and record.status != status:
            continue
        if not entitlements.can_access(record.acl_groups):
            continue
        visible.append(record)
    return visible
