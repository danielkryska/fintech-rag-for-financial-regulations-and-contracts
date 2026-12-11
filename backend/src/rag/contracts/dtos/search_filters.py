"""Generated from JSON Schema. Do not edit by hand."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class SearchFilters(BaseModel):
    """Mandatory filters applied identically to the BM25 and dense queries. An empty ACL group
    list is invalid; the worker fails closed before searching.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    tenant: str = Field(pattern="^[a-z0-9][a-z0-9-]{0,62}$")
    aclGroups: list[str] = Field(min_length=1, max_length=64)
    docClass: Literal["general", "regulated", "client"] | None = None
    docIds: list[str] | None = None
