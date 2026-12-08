"""Metric instruments for the embedding worker (ADR-0017).

Every ingestion run records the cache hit rate, the number of model calls, the
input tokens and cost, and the latency. The instruments bind to the process meter
provider; without an exporter they are no-ops, which keeps tests offline.
"""

from __future__ import annotations

from dataclasses import dataclass

from opentelemetry import metrics

_METER = metrics.get_meter("rag.embedding_worker")
_CACHE_HITS = _METER.create_counter(
    "embedding.cache.hits",
    description="Embedding cache hits",
)
_CACHE_MISSES = _METER.create_counter(
    "embedding.cache.misses",
    description="Embedding cache misses",
)
_MODEL_CALLS = _METER.create_counter(
    "embedding.model.calls",
    description="Embedding model calls",
)
_INPUT_TOKENS = _METER.create_counter(
    "embedding.input.tokens",
    description="Input tokens sent to the embedding model",
)
_COST = _METER.create_counter(
    "embedding.cost",
    description="Estimated embedding cost",
    unit="USD",
)
_FAILURES = _METER.create_counter(
    "embedding.failures",
    description="Embedding failures",
)
_LATENCY = _METER.create_histogram(
    "embedding.latency",
    description="Embedding worker latency",
    unit="ms",
)
_HIT_RATE = _METER.create_histogram(
    "embedding.cache.hit_rate",
    description="Embedding cache hit rate per document batch",
)


@dataclass(slots=True)
class EmbeddingRun:
    cache_hits: int = 0
    cache_misses: int = 0
    model_calls: int = 0
    input_tokens: int = 0
    cost: float = 0.0

    @property
    def hit_rate(self) -> float:
        total = self.cache_hits + self.cache_misses
        return self.cache_hits / total if total else 0.0


def record_run(run: EmbeddingRun, latency_ms: float) -> None:
    _CACHE_HITS.add(run.cache_hits)
    _CACHE_MISSES.add(run.cache_misses)
    _MODEL_CALLS.add(run.model_calls)
    _INPUT_TOKENS.add(run.input_tokens)
    _COST.add(run.cost)
    _LATENCY.record(latency_ms)
    _HIT_RATE.record(run.hit_rate)


def record_failure() -> None:
    _FAILURES.add(1)
