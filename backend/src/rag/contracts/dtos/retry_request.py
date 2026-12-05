"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class RetryRequest(BaseModel):
    """Body of POST /documents/{docId}/retry. The server derives the failed step from the
    processing record, so the body carries no fields.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)
