"""Spans managed by context managers, failures recorded on the span."""

from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

tracer = trace.get_tracer(__name__)


def charge(order):
    with tracer.start_as_current_span("charge") as span:
        span.set_attribute("order.id", order["id"])
        try:
            return order["total"] / order["count"]
        except ZeroDivisionError as exc:
            span.record_exception(exc)
            span.set_status(Status(StatusCode.ERROR))
            return 0
