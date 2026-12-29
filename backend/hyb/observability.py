"""Structured logs with secrets removed, and optional OpenTelemetry export."""
import logging
import re
from collections.abc import MutableMapping
from typing import Any

import structlog

from .config import get_settings

_SECRET_KEY = re.compile(r"(pass(word)?|secret|token|authorization|cookie|api_?key|credential)$", re.I)
_SECRET_VALUE = re.compile(r"(sk-[\w-]{8,}|Bearer\s+\S+|AIza[\w-]{20,})")


def redact(_: Any, __: str, event: MutableMapping[str, Any]) -> MutableMapping[str, Any]:
    for k, v in list(event.items()):
        if _SECRET_KEY.search(k):
            event[k] = "[removed]"
        elif isinstance(v, str):
            event[k] = _SECRET_VALUE.sub("[removed]", v)
    return event


def configure() -> None:
    s = get_settings()
    structlog.configure(
        processors=[structlog.contextvars.merge_contextvars, structlog.processors.add_log_level, structlog.processors.TimeStamper(fmt="iso", utc=True),
                    structlog.processors.format_exc_info, redact,
                    structlog.dev.ConsoleRenderer(colors=False) if s.env == "development" else structlog.processors.JSONRenderer()],
        wrapper_class=structlog.make_filtering_bound_logger(logging.getLevelNamesMapping().get(s.log_level.upper(), logging.INFO)),
        cache_logger_on_first_use=False)
    _tracing()


def _tracing() -> None:
    """Export traces when the standard OTEL_EXPORTER_OTLP_ENDPOINT variable is set and the otel extra is installed."""
    import os
    if not os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return
    try:
        from opentelemetry import trace
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError:
        structlog.get_logger().warning("otel_not_installed", hint="pip install 'hyb-ai[otel]'")
        return
    provider = TracerProvider()
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
