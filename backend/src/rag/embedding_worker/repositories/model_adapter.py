"""The embedding worker's model adapter, shared from ``rag.commons``."""

from __future__ import annotations

from rag.commons.model_adapter import (
    EMBEDDING_DIMENSIONS,
    BedrockTitanAdapter,
    EmbeddingBatch,
    ModelAdapter,
    OllamaBgeM3Adapter,
    build_model_adapter,
)

__all__ = [
    "EMBEDDING_DIMENSIONS",
    "BedrockTitanAdapter",
    "EmbeddingBatch",
    "ModelAdapter",
    "OllamaBgeM3Adapter",
    "build_model_adapter",
]
