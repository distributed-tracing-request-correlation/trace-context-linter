"""Legacy headers kept alongside W3C traceparent during a migration."""

from opentelemetry.propagate import inject


def build_headers(request):
    headers = {"X-Request-ID": request.get("id")}
    headers["traceparent"] = request.get("traceparent", "")
    inject(headers)
    return headers
