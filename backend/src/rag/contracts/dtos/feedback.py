"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Feedback(BaseModel):
    """Body of POST /feedback. Only the asker may rate a message; the rating is a thumb with a
    machine-readable reason and never free text.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    msgId: str = Field(min_length=1, max_length=64)
    rating: Literal["up", "down"]
    reasonCode: str | None = Field(default=None, max_length=64, pattern="^[A-Z][A-Z0-9_]*$")
