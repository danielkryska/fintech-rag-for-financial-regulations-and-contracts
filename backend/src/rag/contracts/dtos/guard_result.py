"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class GuardResult(BaseModel):
    """Outcome of the input guardrail in query preparation. A blocked question is returned as a
    denied result instead of a prepared query.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    label: Literal["clean", "stripped", "blocked"]
    reasonCode: str | None = Field(default=None, max_length=64, pattern="^[A-Z][A-Z0-9_]*$")
