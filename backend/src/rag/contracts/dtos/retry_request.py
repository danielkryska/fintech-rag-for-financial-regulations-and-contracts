"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class RetryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
