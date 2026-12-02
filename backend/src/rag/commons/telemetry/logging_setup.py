"""Logging setup with the deny-list filter installed on every handler."""

from __future__ import annotations

import logging
from typing import IO

from rag.commons.telemetry.denylist import add_deny_list_filter

_LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s %(message)s"


def setup_logging(level: str = "INFO", *, stream: IO[str] | None = None) -> None:
    """Configure root logging and install the deny-list filter.

    Safe to call more than once: existing handlers keep their formatter and are
    only given the filter if they do not have it yet.
    """
    root = logging.getLogger()
    root.setLevel(level.upper())
    if not root.handlers:
        handler = logging.StreamHandler(stream)
        handler.setFormatter(logging.Formatter(_LOG_FORMAT))
        root.addHandler(handler)
    for existing in root.handlers:
        add_deny_list_filter(existing)
