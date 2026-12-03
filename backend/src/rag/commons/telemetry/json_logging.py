"""Structured JSON log lines for workers that must emit them (the authorizer).

Only the standard record fields plus explicitly supplied ``extra`` fields are
emitted. Any field named in the deny-list is dropped, matching the text-log
filter, so a caller cannot leak ``question``, ``text``, or a token this way.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from rag.commons.telemetry.denylist import is_denied_field, sanitize_log_value
from rag.commons.telemetry.fields import current_log_fields

#: Attributes every ``LogRecord`` carries; they are not user-supplied extras.
_RESERVED_ATTRIBUTES: frozenset[str] = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "message",
        "module",
        "msecs",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "taskName",
        "thread",
        "threadName",
    }
)

_TIMESTAMP_FORMAT = "%Y-%m-%dT%H:%M:%S%z"


class JsonFormatter(logging.Formatter):
    """Render a log record as a single-line JSON object."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": self.formatTime(record, _TIMESTAMP_FORMAT),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        # Handler-bound metadata (document ids, names, sizes, tenant, stage).
        # Merged here as well as by LogFieldsFilter so a JSON handler that was
        # added without the filter still renders it.
        for key, value in current_log_fields().items():
            if key in payload or key in _RESERVED_ATTRIBUTES or key.startswith("_"):
                continue
            if is_denied_field(key):
                continue
            payload[key] = sanitize_log_value(value)
        for key, value in record.__dict__.items():
            if key in _RESERVED_ATTRIBUTES or key.startswith("_") or is_denied_field(key):
                continue
            payload[key] = sanitize_log_value(value)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str, separators=(",", ":"))
