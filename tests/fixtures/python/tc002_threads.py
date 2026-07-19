"""Work handed to pools without copying context."""

import threading
from concurrent.futures import ThreadPoolExecutor


def handle(item):
    return item * 2


def spawn(item):
    thread = threading.Thread(target=handle, args=(item,))
    thread.start()
    return thread


def fan_out(items):
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(handle, items))


def submit_all(items):
    pool = ThreadPoolExecutor(max_workers=4)
    return [pool.submit(handle, item) for item in items]
