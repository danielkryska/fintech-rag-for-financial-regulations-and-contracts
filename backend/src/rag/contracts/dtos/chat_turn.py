"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ChatTurn(BaseModel):
    """One prior turn of a chat, sent with a question. The browser keeps the context in memory
    only; the request carries at most six turns.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    role: Literal["user", "assistant"]
    text: str = Field(min_length=1, max_length=4000)
