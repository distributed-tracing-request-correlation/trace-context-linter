"""HTTP client with instrumentation enabled — nothing to report."""

import requests
from opentelemetry.instrumentation.requests import RequestsInstrumentor

RequestsInstrumentor().instrument()


def fetch_user(user_id):
    return requests.get(f"https://users.internal/{user_id}", timeout=5).json()
