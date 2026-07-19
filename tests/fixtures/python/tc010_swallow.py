"""Failures hidden from the span."""

from opentelemetry import trace

tracer = trace.get_tracer(__name__)


def settle(order):
    with tracer.start_as_current_span("settle"):
        try:
            return order["total"] / order["count"]
        except ZeroDivisionError:
            pass
    return 0
