# tracelint: ignore-file[TC001]
"""TC001 is disabled for this whole file; TC002 still applies."""

import threading

import requests


def fetch(url):
    return requests.get(url, timeout=5)


def spawn(fn):
    threading.Thread(target=fn).start()
