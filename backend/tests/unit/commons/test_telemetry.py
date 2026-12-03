"""Telemetry: the log deny-list and OTel setup never export to the network in tests."""

from __future__ import annotations

import io
import json
import logging
from typing import Any

from hypothesis import given
from hypothesis import strategies as st
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from rag.commons.settings import Settings
from rag.commons.telemetry import (
    DENY_LIST_FIELDS,
    DenyListFilter,
    JsonFormatter,
    LogFieldsFilter,
    add_deny_list_filter,
    add_log_fields_filter,
    bind_log_fields,
    current_log_fields,
    current_trace_id,
    document_log_fields,
    extract_trace_context,
    inject_trace_context,
    is_denied_field,
    sanitize_log_value,
    setup_logging,
    setup_telemetry,
)


class ListHandler(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[dict[str, Any]] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(dict(record.__dict__))


def test_deny_list_contains_the_security_fields() -> None:
    assert frozenset({"question", "text", "piiBlock", "value", "prompt", "answer"}) == (
        DENY_LIST_FIELDS
    )


def test_is_denied_field_is_case_insensitive() -> None:
    for field in DENY_LIST_FIELDS:
        assert is_denied_field(field)
        assert is_denied_field(field.upper())
        assert is_denied_field(field.swapcase())

    assert is_denied_field("userId") is False
    assert is_denied_field("chunkCount") is False


@given(st.sampled_from(sorted(DENY_LIST_FIELDS)))
def test_hypothesis_deny_list_case_variants(field: str) -> None:
    assert is_denied_field(field.title())
    assert is_denied_field(field.casefold())


def test_filter_drops_deny_listed_extra_fields() -> None:
    logger = logging.getLogger("test.telemetry.deny")
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    handler = ListHandler()
    handler.addFilter(DenyListFilter())
    logger.handlers = [handler]

    logger.info(
        "work done",
        extra={
            "question": "what is X?",
            "text": "chunk text",
            "piiBlock": {"value": "secret"},
            "value": "secret",
            "prompt": "prompt text",
            "answer": "answer text",
            "userId": "u-1",
            "chunkCount": 4,
        },
    )

    record = handler.records[0]
    for field in DENY_LIST_FIELDS:
        assert field not in record
    assert record["userId"] == "u-1"
    assert record["chunkCount"] == 4


def test_filter_sanitizes_nested_mappings() -> None:
    logger = logging.getLogger("test.telemetry.nested")
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    handler = ListHandler()
    handler.addFilter(DenyListFilter())
    logger.handlers = [handler]

    logger.info("nested", extra={"metadata": {"value": "secret", "docId": "doc-1"}})

    assert handler.records[0]["metadata"] == {"docId": "doc-1"}


def test_sanitize_log_value_handles_scalars_and_lists() -> None:
    assert sanitize_log_value("plain") == "plain"
    assert sanitize_log_value({"text": "secret", "count": 2}) == {"count": 2}
    assert sanitize_log_value([{"prompt": "x", "docId": "d"}]) == [{"docId": "d"}]


def test_add_deny_list_filter_is_idempotent() -> None:
    handler = ListHandler()

    add_deny_list_filter(handler)
    add_deny_list_filter(handler)

    filters = [item for item in handler.filters if isinstance(item, DenyListFilter)]
    assert len(filters) == 1


def test_setup_logging_installs_the_filter() -> None:
    root = logging.getLogger()
    setup_logging("INFO")

    assert any(
        isinstance(item, DenyListFilter) for handler in root.handlers for item in handler.filters
    )
    assert any(
        isinstance(item, LogFieldsFilter) for handler in root.handlers for item in handler.filters
    )


def _json_log(logger_name: str, **extra: Any) -> dict[str, Any]:
    logger = logging.getLogger(logger_name)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonFormatter())
    add_deny_list_filter(handler)
    logger.handlers = [handler]

    logger.info("authorizer decision", extra=extra)

    return json.loads(stream.getvalue().strip())


def test_json_formatter_emits_one_structured_line() -> None:
    payload = _json_log(
        "test.telemetry.json.shape",
        event="authorizer_decision",
        decision="allow",
        route="GET /documents",
        reason="OK",
        request_id="req-1",
        latency_ms=1.5,
    )

    assert payload["message"] == "authorizer decision"
    assert payload["level"] == "INFO"
    assert payload["logger"] == "test.telemetry.json.shape"
    assert payload["event"] == "authorizer_decision"
    assert payload["decision"] == "allow"
    assert payload["route"] == "GET /documents"
    assert payload["reason"] == "OK"
    assert payload["request_id"] == "req-1"
    assert payload["latency_ms"] == 1.5


def test_json_formatter_drops_deny_listed_fields() -> None:
    payload = _json_log(
        "test.telemetry.json.deny",
        question="what is X?",
        text="chunk text",
        piiBlock={"value": "secret"},
        value="secret",
        prompt="prompt text",
        answer="answer text",
        userId="u-1",
        chunkCount=4,
    )

    for field in DENY_LIST_FIELDS:
        assert field not in payload
    assert payload["userId"] == "u-1"
    assert payload["chunkCount"] == 4


def test_json_formatter_sanitizes_nested_mappings() -> None:
    payload = _json_log(
        "test.telemetry.json.nested",
        metadata={"value": "secret", "docId": "doc-1"},
    )

    assert payload["metadata"] == {"docId": "doc-1"}


def test_document_log_fields_uses_doc_name_and_omits_unknown_values() -> None:
    fields = document_log_fields(
        doc_id="doc-1",
        doc_name="policy.pdf",
        size_bytes=100,
        tenant="acme",
        stage="upload",
    )

    assert fields == {
        "docId": "doc-1",
        "docName": "policy.pdf",
        "sizeBytes": 100,
        "tenant": "acme",
        "stage": "upload",
    }
    assert document_log_fields(stage="list") == {"stage": "list"}


def test_bind_log_fields_propagates_to_every_json_record() -> None:
    with bind_log_fields(
        stage="upload",
        docId="doc-1",
        docName="policy.pdf",
        sizeBytes=100,
        tenant="acme",
    ):
        payload = _json_log("test.telemetry.fields.json")

    assert payload["stage"] == "upload"
    assert payload["docId"] == "doc-1"
    assert payload["docName"] == "policy.pdf"
    assert payload["sizeBytes"] == 100
    assert payload["tenant"] == "acme"


def test_bind_log_fields_drops_deny_listed_and_none_values() -> None:
    with bind_log_fields(
        stage="get",
        docId="doc-1",
        question="what is X?",
        text="chunk text",
        value="secret",
        tenant=None,
    ):
        assert current_log_fields() == {"stage": "get", "docId": "doc-1"}


def test_bind_log_fields_restores_the_previous_context() -> None:
    assert current_log_fields() == {}

    with bind_log_fields(stage="upload"):
        with bind_log_fields(docId="doc-1"):
            assert current_log_fields() == {"stage": "upload", "docId": "doc-1"}
        assert current_log_fields() == {"stage": "upload"}

    assert current_log_fields() == {}


def test_log_fields_filter_copies_metadata_onto_the_record() -> None:
    logger = logging.getLogger("test.telemetry.fields.filter")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    handler = ListHandler()
    handler.addFilter(LogFieldsFilter())
    logger.handlers = [handler]

    with bind_log_fields(stage="get", docId="doc-1", docName="policy.pdf", tenant="acme"):
        logger.info("file request")

    record = handler.records[0]
    assert record["stage"] == "get"
    assert record["docId"] == "doc-1"
    assert record["docName"] == "policy.pdf"
    assert record["tenant"] == "acme"


def test_log_fields_filter_never_adds_a_deny_listed_field() -> None:
    logger = logging.getLogger("test.telemetry.fields.deny")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    handler = ListHandler()
    handler.addFilter(LogFieldsFilter())
    logger.handlers = [handler]

    with bind_log_fields(stage="get", question="what is X?"):
        logger.info("file request")

    assert handler.records[0]["stage"] == "get"
    assert "question" not in handler.records[0]


def test_add_log_fields_filter_is_idempotent() -> None:
    handler = ListHandler()

    add_log_fields_filter(handler)
    add_log_fields_filter(handler)

    filters = [item for item in handler.filters if isinstance(item, LogFieldsFilter)]
    assert len(filters) == 1


def test_setup_telemetry_without_endpoint_does_not_export() -> None:
    handles = setup_telemetry(
        Settings(otlp_endpoint=None, service_name="rag-test"), set_global=False
    )

    assert handles.tracer_provider is not None
    assert handles.meter_provider is not None
    handles.tracer_provider.shutdown()
    handles.meter_provider.shutdown()


def test_setup_telemetry_records_spans_with_injected_exporter() -> None:
    exporter = InMemorySpanExporter()
    handles = setup_telemetry(
        Settings(otlp_endpoint=None, service_name="rag-test"),
        span_exporter=exporter,
        set_global=False,
    )
    tracer = handles.tracer_provider.get_tracer("test")

    with tracer.start_as_current_span("do-work"):
        trace_id = current_trace_id()
        carrier = inject_trace_context()
        extracted = extract_trace_context(carrier)

    spans = exporter.get_finished_spans()
    assert len(spans) == 1
    assert spans[0].name == "do-work"
    assert spans[0].resource.attributes["service.name"] == "rag-test"
    assert trace_id is not None
    assert extracted is not None
    assert extracted.is_valid
    handles.tracer_provider.shutdown()
    handles.meter_provider.shutdown()


def test_extract_trace_context_rejects_invalid_carrier() -> None:
    assert extract_trace_context({"traceparent": "not-a-traceparent"}) is None
    assert extract_trace_context({}) is None


def test_current_trace_id_is_none_outside_a_span() -> None:
    assert current_trace_id() is None
