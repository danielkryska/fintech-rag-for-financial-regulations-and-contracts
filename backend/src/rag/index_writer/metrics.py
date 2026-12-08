from __future__ import annotations

from dataclasses import dataclass

from opentelemetry import metrics

_METER = metrics.get_meter("rag.index_writer")
_WRITE_FAILURES = _METER.create_counter(
    "index_writer.write.failures",
    description="Index writer attempt failures; the queue DLQ alarm is the terminal signal",
)
_ENTRIES = _METER.create_counter(
    "index_writer.entries",
    description="Entries written per store",
)
_BYTES = _METER.create_counter(
    "index_writer.bytes",
    description="Bytes written per store",
)
_INDEX_LAG = _METER.create_histogram(
    "index_writer.index_lag",
    description="Time from delivery to a committed index batch",
    unit="ms",
)
_DOCUMENTS_INDEXED = _METER.create_counter(
    "index_writer.documents.indexed",
    description="Documents marked INDEXED",
)
_DOCUMENTS_FAILED = _METER.create_counter(
    "index_writer.documents.failed",
    description="Documents left unindexed by a failure",
)


@dataclass(slots=True)
class IndexWriterRun:
    children: int = 0
    parents: int = 0
    actions: int = 0
    chunk_bytes: int = 0
    action_bytes: int = 0
    is_last: bool = False


def record_run(run: IndexWriterRun, latency_ms: float) -> None:
    _ENTRIES.add(run.children + run.parents, {"store": "chunks"})
    _ENTRIES.add(run.actions, {"store": "opensearch"})
    _BYTES.add(run.chunk_bytes, {"store": "chunks"})
    _BYTES.add(run.action_bytes, {"store": "opensearch"})
    _INDEX_LAG.record(latency_ms)


def record_failure() -> None:
    _WRITE_FAILURES.add(1)


def record_document_indexed() -> None:
    _DOCUMENTS_INDEXED.add(1)


def record_document_failed() -> None:
    _DOCUMENTS_FAILED.add(1)
