"""OpenTelemetry setup shared by every worker.

The exporter is created only when ``OTEL_EXPORTER_OTLP_ENDPOINT`` is set. Tests
and offline tooling therefore get a working tracer/meter provider with no
network access; a test can also inject an in-memory exporter explicitly.
"""

from __future__ import annotations

from dataclasses import dataclass

from opentelemetry import metrics, trace
from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import (
    OTLPMetricExporter as GrpcMetricExporter,
)
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import (
    OTLPSpanExporter as GrpcSpanExporter,
)
from opentelemetry.exporter.otlp.proto.http.metric_exporter import (
    OTLPMetricExporter as HttpMetricExporter,
)
from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
    OTLPSpanExporter as HttpSpanExporter,
)
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import (
    MetricExporter,
    MetricReader,
    PeriodicExportingMetricReader,
)
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SimpleSpanProcessor,
    SpanExporter,
)

from rag.commons.settings import Settings


@dataclass(frozen=True)
class TelemetryHandles:
    """The providers a worker keeps to shut telemetry down cleanly."""

    tracer_provider: TracerProvider
    meter_provider: MeterProvider


def _build_span_exporter(settings: Settings) -> SpanExporter | None:
    if not settings.traces_enabled or settings.otlp_endpoint is None:
        return None
    if settings.otlp_protocol == "http":
        return HttpSpanExporter(endpoint=settings.otlp_endpoint)
    return GrpcSpanExporter(endpoint=settings.otlp_endpoint, insecure=settings.otlp_insecure)


def _build_metric_reader(settings: Settings) -> MetricReader | None:
    if not settings.metrics_enabled or settings.otlp_endpoint is None:
        return None
    exporter: MetricExporter
    if settings.otlp_protocol == "http":
        exporter = HttpMetricExporter(endpoint=settings.otlp_endpoint)
    else:
        exporter = GrpcMetricExporter(
            endpoint=settings.otlp_endpoint,
            insecure=settings.otlp_insecure,
        )
    return PeriodicExportingMetricReader(exporter)


def setup_telemetry(
    settings: Settings,
    *,
    span_exporter: SpanExporter | None = None,
    metric_reader: MetricReader | None = None,
    set_global: bool = True,
) -> TelemetryHandles:
    """Build OTel providers for a worker process.

    ``span_exporter`` and ``metric_reader`` override the settings, which lets
    tests use in-memory exporters. When ``set_global`` is true the providers are
    registered with the OpenTelemetry globals, as a worker does at startup.
    """
    resource = Resource.create(
        {
            "service.name": settings.service_name,
            "deployment.environment": settings.app_env,
        }
    )
    tracer_provider = TracerProvider(resource=resource)

    exporter = span_exporter if span_exporter is not None else _build_span_exporter(settings)
    if exporter is not None:
        # An injected exporter is usually an in-memory one from a test; an OTLP
        # exporter is batched for production.
        processor = (
            SimpleSpanProcessor(exporter)
            if span_exporter is not None
            else BatchSpanProcessor(exporter)
        )
        tracer_provider.add_span_processor(processor)

    reader = metric_reader if metric_reader is not None else _build_metric_reader(settings)
    meter_provider = MeterProvider(
        resource=resource,
        metric_readers=[reader] if reader is not None else [],
    )

    if set_global:
        trace.set_tracer_provider(tracer_provider)
        metrics.set_meter_provider(meter_provider)

    return TelemetryHandles(tracer_provider=tracer_provider, meter_provider=meter_provider)


def shutdown_telemetry(handles: TelemetryHandles) -> None:
    """Flush and stop both providers."""
    handles.tracer_provider.shutdown()
    handles.meter_provider.shutdown()
