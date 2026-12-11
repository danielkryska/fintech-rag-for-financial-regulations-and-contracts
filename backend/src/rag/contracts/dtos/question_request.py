"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

from rag.contracts.dtos.chat_turn import ChatTurn


class QuestionRequest(BaseModel):
    """Body of POST /questions. The tenant, the caller id, and the message id are assigned
    server-side from the token; the browser sends only the question, the in-memory chat
    context, and an optional file selection.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    question: str = Field(min_length=1, max_length=2000)
    chatContext: list[ChatTurn] = Field(max_length=6)
    fileIds: list[str] | None = None

    @field_validator("fileIds", mode="before")
    @classmethod
    def _reject_explicit_null(cls, value: Any) -> Any:
        """Optional non-null fields accept absence but reject explicit null."""
        if value is None:
            raise ValueError("must not be null")
        return value
