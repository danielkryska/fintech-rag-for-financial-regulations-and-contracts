"""Logging and OpenTelemetry setup shared by every worker."""

from __future__ import annotations

from rag.commons.telemetry.context import (
    current_trace_id,
    extract_trace_context,
    inject_trace_context,
)
from rag.commons.telemetry.denylist import (
    DENY_LIST_FIELDS,
    DenyListFilter,
    add_deny_list_filter,
    is_denied_field,
    sanitize_log_value,
)
from rag.commons.telemetry.fields import (
    LogFieldsFilter,
    add_log_fields_filter,
    bind_log_fields,
    current_log_fields,
    document_log_fields,
)
from rag.commons.telemetry.json_logging import JsonFormatter
from rag.commons.telemetry.logging_setup import setup_logging
from rag.commons.telemetry.otel import TelemetryHandles, setup_telemetry, shutdown_telemetry

__all__ = [
    "DENY_LIST_FIELDS",
    "DenyListFilter",
    "JsonFormatter",
    "LogFieldsFilter",
    "TelemetryHandles",
    "add_deny_list_filter",
    "add_log_fields_filter",
    "bind_log_fields",
    "current_log_fields",
    "current_trace_id",
    "document_log_fields",
    "extract_trace_context",
    "inject_trace_context",
    "is_denied_field",
    "sanitize_log_value",
    "setup_logging",
    "setup_telemetry",
    "shutdown_telemetry",
]
