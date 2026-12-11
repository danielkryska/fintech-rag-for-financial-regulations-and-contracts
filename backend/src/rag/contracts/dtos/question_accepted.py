"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class QuestionAccepted(BaseModel):
    """Response body of POST /questions after the question record and intake audit are written.
    The answer arrives on the stream, not in this response.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    msgId: str = Field(min_length=1, max_length=64)
    streamUrl: str = Field(min_length=1, max_length=2048)
