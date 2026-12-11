"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from rag.contracts.dtos.chat_turn import ChatTurn
from rag.contracts.dtos.entitlements import Entitlements


class QueryMessage(BaseModel):
    """Redacted question published by PII hydration on rag-query-prep.fifo. The question and chat
    context carry placeholders only; the encrypted PII block is opaque and never logged.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    msgId: str = Field(min_length=1, max_length=64)
    userId: str = Field(min_length=1, max_length=128)
    tenant: str = Field(pattern="^[a-z0-9][a-z0-9-]{0,62}$")
    entitlements: Entitlements
    mode: Literal["normal", "retrievalOnly"]
    evaluation: bool
    question: str = Field(min_length=1, max_length=2000)
    chatContext: list[ChatTurn] = Field(max_length=6)
    entityIds: list[str] = Field(max_length=128)
    redactionCounts: dict[str, int]
    piiBlock: str = Field(max_length=65536)
    fileIds: list[str] | None = None

    @field_validator("fileIds", mode="before")
    @classmethod
    def _reject_explicit_null(cls, value: Any) -> Any:
        """Optional non-null fields accept absence but reject explicit null."""
        if value is None:
            raise ValueError("must not be null")
        return value
