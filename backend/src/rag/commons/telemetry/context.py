from __future__ import annotations

from collections.abc import Mapping

from opentelemetry import trace
from opentelemetry.propagate import extract, inject
from opentelemetry.trace import SpanContext


def inject_trace_context(carrier: dict[str, str] | None = None) -> dict[str, str]:
    target = {} if carrier is None else carrier
    inject(target)
    return target


def extract_trace_context(carrier: Mapping[str, str]) -> SpanContext | None:
    context = extract(dict(carrier))
    span_context = trace.get_current_span(context).get_span_context()
    return span_context if span_context.is_valid else None


def current_trace_id() -> str | None:
    span_context = trace.get_current_span().get_span_context()
    if not span_context.is_valid:
        return None
    return format(span_context.trace_id, "032x")
