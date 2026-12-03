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
