"""Outbound HTTP with no instrumentation import at all."""

import requests
import urllib.request


def fetch_user(user_id):
    response = requests.get(f"https://users.internal/{user_id}", timeout=5)
    return response.json()


def fetch_config():
    with urllib.request.urlopen("https://config.internal/app") as handle:
        return handle.read()
