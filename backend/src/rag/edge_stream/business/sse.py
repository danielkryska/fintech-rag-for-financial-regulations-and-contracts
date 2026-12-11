"""SSE framing and the Last-Event-ID parser."""

from __future__ import annotations

import re

from rag.contracts.dtos import StreamEvent

_ENTRY_ID = re.compile(r"^\d+-\d+$")


def sse_frame(entry_id: str | None, event: StreamEvent) -> str:
    lines: list[str] = []
    if entry_id:
        lines.append(f"id: {entry_id}")
    lines.append(f"event: {event.type}")
    lines.append(f"data: {event.model_dump_json()}")
    return "\n".join(lines) + "\n\n"


def keepalive_frame() -> str:
    return ": keepalive\n\n"


def parse_last_event_id(value: str | None) -> str:
    if value is None:
        return "0-0"
    candidate = value.strip()
    return candidate if _ENTRY_ID.match(candidate) else "0-0"
