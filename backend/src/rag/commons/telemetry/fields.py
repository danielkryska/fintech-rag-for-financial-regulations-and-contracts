"""Structured metadata attached to log records at a handler boundary.

Only non-content metadata belongs here: document ids, file names, sizes,
tenants, and stage labels. The deny-list still drops question text, chunk text,
PII blocks, prompts, and answers; content is never a log field.

The values live in a :class:`contextvars.ContextVar` so a handler can bind them
once and every log record emitted in that request, including records from the
business layer, carries them. :class:`LogFieldsFilter` copies them onto each
``LogRecord``; the JSON formatter then renders them as top-level fields.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from rag.commons.telemetry.denylist import is_denied_field, sanitize_log_value

_LOG_FIELDS: ContextVar[Mapping[str, Any] | None] = ContextVar(
    "rag_log_fields",
    default=None,
)


def current_log_fields() -> dict[str, Any]:
    """Return a copy of the structured fields bound to the current context."""
    return dict(_LOG_FIELDS.get() or {})


def _clean_fields(fields: Mapping[str, Any]) -> dict[str, Any]:
    return {
        str(name): sanitize_log_value(value)
        for name, value in fields.items()
        if value is not None and not is_denied_field(str(name))
    }


@contextmanager
def bind_log_fields(**fields: Any) -> Iterator[None]:
    """Attach metadata to every log record emitted inside the context.

    ``None`` removes a field from the active set, so a nested bind can clear an
    unknown value. Deny-listed names are ignored.
    """
    merged = {**current_log_fields(), **fields}
    token = _LOG_FIELDS.set(_clean_fields(merged))
    try:
        yield
    finally:
        _LOG_FIELDS.reset(token)


def _bounded(value: str | None, limit: int) -> str | None:
    return value[:limit] if value is not None else None


def document_log_fields(
    *,
    doc_id: str | None = None,
    doc_name: str | None = None,
    size_bytes: int | None = None,
    tenant: str | None = None,
    stage: str | None = None,
) -> dict[str, Any]:
    """Return the minimal document metadata, omitting fields that are unknown.

    ``docName`` is used instead of ``filename`` because ``filename`` is a
    reserved ``LogRecord`` attribute (the source file of the log call). The
    values are bounded so a malformed object key cannot create an oversized log
    line.
    """
    values: dict[str, Any] = {
        "docId": _bounded(doc_id, 64),
        "docName": _bounded(doc_name, 255),
        "sizeBytes": size_bytes,
        "tenant": _bounded(tenant, 64),
        "stage": _bounded(stage, 32),
    }
    return {name: value for name, value in values.items() if value is not None}


class LogFieldsFilter(logging.Filter):
    """Copy context-bound structured fields onto a log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        for name, value in current_log_fields().items():
            if name in record.__dict__ or is_denied_field(name):
                continue
            record.__dict__[name] = sanitize_log_value(value)
        return True


def add_log_fields_filter(handler: logging.Handler) -> logging.Handler:
    """Attach the structured-field filter to ``handler`` once."""
    if not any(isinstance(item, LogFieldsFilter) for item in handler.filters):
        handler.addFilter(LogFieldsFilter())
    return handler
