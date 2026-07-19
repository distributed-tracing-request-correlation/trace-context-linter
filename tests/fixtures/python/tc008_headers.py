"""Legacy correlation headers only; no W3C header is ever set."""

import uuid

CORRELATION_HEADER = "X-Correlation-ID"


def build_headers(request):
    return {
        "X-Request-ID": request.get("id", str(uuid.uuid4())),
        CORRELATION_HEADER: request.get("correlation_id"),
        "X-B3-TraceId": request.get("trace_id"),
    }
