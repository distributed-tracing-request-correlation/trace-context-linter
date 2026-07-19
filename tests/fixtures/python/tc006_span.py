"""Manual spans that are never made current."""

from opentelemetry import trace

tracer = trace.get_tracer(__name__)


def charge(order):
    span = tracer.start_span("charge")
    span.set_attribute("order.id", order["id"])
    return order["total"]
