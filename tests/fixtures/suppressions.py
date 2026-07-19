"""Every finding in this file is suppressed by an inline comment."""

import threading

import requests


def fetch(url):
    return requests.get(url, timeout=5)  # tracelint: ignore[TC001]


def spawn(fn):
    thread = threading.Thread(target=fn)  # tracelint: ignore
    thread.start()
    return thread
