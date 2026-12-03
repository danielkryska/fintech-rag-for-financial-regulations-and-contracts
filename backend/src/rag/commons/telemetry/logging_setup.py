"""Logging setup with the deny-list filter installed on every handler."""

from __future__ import annotations

import logging
from typing import IO

from rag.commons.telemetry.denylist import add_deny_list_filter
from rag.commons.telemetry.fields import add_log_fields_filter
from rag.commons.telemetry.json_logging import JsonFormatter

_LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


def setup_logging(
    level: str = "INFO",
    *,
    stream: IO[str] | None = None,
    json_output: bool = False,
) -> None:
    """Configure root logging and install the deny-list filter.

    ``json_output`` selects structured JSON lines when this call creates the
    root handler (the authorizer and file service need JSON; other workers keep
    text). Safe to call more than once: existing handlers keep their formatter
    and are only given the filters if they do not have them yet.
    """
    root = logging.getLogger()
    root.setLevel(level.upper())
    if not root.handlers:
        handler = logging.StreamHandler(stream)
        formatter: logging.Formatter = (
            JsonFormatter() if json_output else logging.Formatter(_LOG_FORMAT)
        )
        handler.setFormatter(formatter)
        root.addHandler(handler)
    for existing in root.handlers:
        add_log_fields_filter(existing)
        add_deny_list_filter(existing)
