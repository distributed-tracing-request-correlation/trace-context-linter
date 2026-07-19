"""Legacy header plumbing left over from the pre-OTel gateway."""


def forward_headers(request):
    return {
        "X-Request-ID": request.headers.get("X-Request-ID"),
        "X-B3-TraceId": request.headers.get("X-B3-TraceId"),
    }
