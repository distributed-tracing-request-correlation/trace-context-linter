"""Legacy headers preserved for the old gateway, alongside W3C traceparent."""

from opentelemetry.propagate import inject


def forward_headers(request):
    headers = {
        "X-Request-ID": request.headers.get("X-Request-ID"),
    }
    inject(headers)  # adds traceparent (and tracestate) for OTel-aware peers
    return headers
