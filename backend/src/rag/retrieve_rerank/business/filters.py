"""Entitlements to mandatory search filters, fail closed.

An empty group set or class set means no retrieval call is made. The contract's
``docClass`` is a single value, so it is set only when the caller is entitled to
exactly one class; the entitlement filter is also applied to the returned hits
so a multi-class caller never sees a disallowed class.
"""

from __future__ import annotations

from rag.commons.errors import ErrorCode, PermanentError
from rag.contracts.dtos import PreparedQueryMessage, SearchFilters


def build_filters(job: PreparedQueryMessage) -> SearchFilters:
    entitlements = job.entitlements
    groups = sorted(set(entitlements.groups))
    classes = sorted(set(entitlements.classes))
    if not groups:
        raise PermanentError(ErrorCode.ENTITLEMENT_MISSING, "the caller has no ACL groups")
    if not classes:
        raise PermanentError(ErrorCode.ENTITLEMENT_MISSING, "the caller has no document classes")
    return SearchFilters(
        tenant=job.tenant,
        aclGroups=groups,
        docClass=classes[0] if len(classes) == 1 else None,
        docIds=list(job.fileIds) if job.fileIds else None,
    )


def allowed_classes(job: PreparedQueryMessage) -> frozenset[str]:
    return frozenset(job.entitlements.classes)
