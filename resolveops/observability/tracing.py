"""OpenTelemetry tracing, exported to a local Arize Phoenix collector.

Like Application Insights distributed tracing: each user query is a trace; each LLM call, tool call
and retrieval is a span with attributes (tokens, latency, model). When PHOENIX_ENABLED=false a no-op
tracer is used, so code can always call `span(...)` without checks.

Start Phoenix (UI on http://localhost:6006):  .venv/bin/phoenix serve
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

from resolveops.observability.redaction import redact

_INITIALISED = False
_TRACER_NAME = "resolveops"


def setup_tracing(service_name: str = "resolveops", *, enabled: bool = False,
                  endpoint: str = "http://localhost:6006/v1/traces") -> None:
    """Call once at process start. Safe to call repeatedly."""
    global _INITIALISED
    if _INITIALISED or not enabled:
        return
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

    provider = TracerProvider(resource=Resource.create({
        "service.name": service_name,
        "openinference.project.name": service_name,   # Phoenix groups traces by project
    }))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
    trace.set_tracer_provider(provider)
    _INITIALISED = True


def setup_from_settings() -> None:
    from resolveops.config import get_settings
    from resolveops.observability.logging import configure_logging

    s = get_settings()
    configure_logging(s.obs.log_level)
    setup_tracing(s.obs.service_name, enabled=s.obs.phoenix_enabled, endpoint=s.obs.phoenix_collector_endpoint)


def _clean(value: Any) -> Any:
    if isinstance(value, str):
        return redact(value)[:8000]
    if isinstance(value, (int, float, bool)):
        return value
    return redact(str(value))[:8000]


@contextmanager
def span(name: str, kind: str = "CHAIN", **attributes: Any) -> Iterator[trace.Span]:
    """with span("llm.chat", kind="LLM", model=...) as s: s.set_attribute(...)

    `kind` follows OpenInference span kinds (LLM, CHAIN, TOOL, RETRIEVER, RERANKER, EMBEDDING, AGENT)
    so Phoenix renders the right icons and views.
    """
    tracer = trace.get_tracer(_TRACER_NAME)
    with tracer.start_as_current_span(name) as s:
        s.set_attribute("openinference.span.kind", kind)
        for key, value in attributes.items():
            if value is not None:
                s.set_attribute(key, _clean(value))
        yield s


def current_trace_id() -> str | None:
    ctx = trace.get_current_span().get_span_context()
    return format(ctx.trace_id, "032x") if ctx.is_valid else None
