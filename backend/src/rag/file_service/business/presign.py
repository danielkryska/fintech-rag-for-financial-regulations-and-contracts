"""Object-key and presign policy helpers (drawn as ``Presign policy``).

The raw object key is ``raw/<tenant>/<docId>/<version>/<filename>``. It is built
server-side from the directory tenant and the generated id, never from a
request-supplied path. The registration consumer parses the same key layout to
find the record it must verify.
"""

from __future__ import annotations

from urllib.parse import unquote_plus

from rag.file_service.models import RegistrationTarget

_RAW_PREFIX = "raw"
_KEY_PARTS = 5


def build_object_key(*, tenant: str, doc_id: str, version: int, filename: str) -> str:
    """Build the canonical raw-object key."""
    return f"{_RAW_PREFIX}/{tenant}/{doc_id}/{version}/{filename}"


def parse_object_key(key: str) -> RegistrationTarget | None:
    """Decode a raw-object key, or return ``None`` when it is not one."""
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
