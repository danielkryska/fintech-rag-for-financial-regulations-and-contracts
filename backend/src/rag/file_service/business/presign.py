"""Raw object key ``raw/<tenant>/<docId>/<version>/<filename>``, built server-side."""

from __future__ import annotations

from urllib.parse import unquote_plus

from rag.file_service.models import RegistrationTarget

_RAW_PREFIX = "raw"
_KEY_PARTS = 5


def build_object_key(*, tenant: str, doc_id: str, version: int, filename: str) -> str:
    return f"{_RAW_PREFIX}/{tenant}/{doc_id}/{version}/{filename}"


def parse_object_key(key: str) -> RegistrationTarget | None:
    decoded = unquote_plus(key)
    parts = decoded.split("/", _KEY_PARTS - 1)
    if len(parts) != _KEY_PARTS or parts[0] != _RAW_PREFIX:
        return None
    _, tenant, raw_doc_id, raw_version, filename = parts
    if not tenant or not raw_doc_id or not filename:
        return None
    try:
        version = int(raw_version)
    except ValueError:
        return None
    if version < 1:
        return None
    return RegistrationTarget(
        tenant=tenant,
        doc_id=raw_doc_id,
        version=version,
        filename=filename,
    )
