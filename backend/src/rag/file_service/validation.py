"""Pure validation rules for the files slice (drawn as ``Validation rules``).

Everything here is side-effect free so the rules can be unit-tested without AWS
or the network. Errors carry a code only; request payloads never enter a message.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

from rag.commons.errors import ErrorCode, PermanentError

_UNSAFE_FILENAME_CHARS = re.compile(r"[^A-Za-z0-9._ -]+")
_WHITESPACE = re.compile(r"\s+")
_MAX_FILENAME = 255
_MAX_EXTENSION = 10


def sanitise_filename(raw: str) -> str:
    """Return a safe display name derived from ``raw``.

    Path separators are reduced to the last segment (so a browser that sends a
    full path cannot escape the object prefix), control characters are removed,
    and characters outside a conservative set become ``_``. The result is never
    empty, ``.`` or ``..``.
    """
    name = unicodedata.normalize("NFKC", raw).replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(char for char in name if char.isprintable())
    name = _UNSAFE_FILENAME_CHARS.sub("_", name)
    name = _WHITESPACE.sub(" ", name).strip().strip(".")
    if not name or name in {".", ".."}:
        raise PermanentError(ErrorCode.VALIDATION_FAILED, "filename is not usable")
    if len(name) > _MAX_FILENAME:
        stem, dot, extension = name.rpartition(".")
        if dot and 0 < len(extension) <= _MAX_EXTENSION:
            keep = _MAX_FILENAME - len(extension) - 1
            name = f"{stem[:keep]}.{extension}"
        else:
            name = name[:_MAX_FILENAME]
    return name


def require_acl_subset(acl_groups: Iterable[str], caller_groups: Iterable[str]) -> None:
    """Raise ``FORBIDDEN`` when an ACL group is not one of the caller's groups.

    The caller's groups are the directory-resolved entitlements, never the
    signed token claims (ADR-0011).
    """
    allowed = set(caller_groups)
    if any(group not in allowed for group in acl_groups):
        raise PermanentError(
            ErrorCode.FORBIDDEN,
            "an acl group is not one of the caller's groups",
        )


def require_size(size_bytes: int, max_upload_bytes: int) -> None:
    """Raise ``VALIDATION_FAILED`` when the declared size exceeds the v1 limit."""
    if size_bytes < 1 or size_bytes > max_upload_bytes:
        raise PermanentError(
            ErrorCode.VALIDATION_FAILED,
            "the declared object size is outside the accepted range",
        )
