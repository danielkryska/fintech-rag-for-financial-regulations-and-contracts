"""The log deny-list.

Logs carry ids, counts, and codes only. Any field named in this list is removed
before a record reaches a formatter, including inside nested mappings.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

DENY_LIST_FIELDS: frozenset[str] = frozenset(
    {"question", "text", "piiBlock", "value", "prompt", "answer"}
)

_NORMALISED_DENY_LIST = frozenset(field.casefold() for field in DENY_LIST_FIELDS)


def is_denied_field(name: str) -> bool:
    """Return whether ``name`` is one of the deny-listed field names."""
    return name.casefold() in _NORMALISED_DENY_LIST


def sanitize_log_value(value: Any) -> Any:
    """Recursively remove deny-listed keys from mappings used in a log record."""
    if isinstance(value, Mapping):
        return {
            key: sanitize_log_value(item)
            for key, item in value.items()
            if not is_denied_field(str(key))
        }
    if isinstance(value, list):
        return [sanitize_log_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(sanitize_log_value(item) for item in value)
    return value


class DenyListFilter(logging.Filter):
    """Remove deny-listed fields from a log record before formatting."""

    def filter(self, record: logging.LogRecord) -> bool:
        for key in list(record.__dict__):
            if is_denied_field(key):
                del record.__dict__[key]
                continue
            value = record.__dict__[key]
            if isinstance(value, (Mapping, list, tuple)):
                record.__dict__[key] = sanitize_log_value(value)
        return True


def add_deny_list_filter(handler: logging.Handler) -> logging.Handler:
    """Attach the deny-list filter to ``handler`` once."""
    if not any(isinstance(item, DenyListFilter) for item in handler.filters):
        handler.addFilter(DenyListFilter())
    return handler
