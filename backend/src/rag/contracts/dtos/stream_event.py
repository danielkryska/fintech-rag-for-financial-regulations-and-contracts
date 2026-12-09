"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from rag.contracts.dtos.stream_outcome import StreamOutcome
from rag.contracts.dtos.stream_usage import StreamUsage


class StreamEvent(BaseModel):
    """One event on the answer stream. The answer worker appends events with XADD; the edge
    relays them over SSE and uses the stream entry id as the SSE id. The type decides which
    field is required.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    msgId: str = Field(min_length=1, max_length=64)
    seq: int = Field(ge=1)
    type: Literal["status", "token", "citation", "final", "error"]
    status: str | None = Field(default=None, max_length=64, pattern="^[a-z][a-z0-9_]*$")
    text: str | None = Field(default=None, max_length=8000)
    n: int | None = Field(default=None, ge=1, le=20)
    chunkId: str | None = Field(default=None, pattern="^[a-f0-9]{16}$")
    outcome: StreamOutcome | None = None
    usage: StreamUsage | None = None
    code: str | None = Field(default=None, max_length=64, pattern="^[A-Z][A-Z0-9_]*$")
    message: str | None = Field(default=None, min_length=1, max_length=256)
