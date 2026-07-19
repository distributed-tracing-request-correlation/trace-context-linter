"""Thread pool that carries the active context into each worker."""

import contextvars
import threading
from concurrent.futures import ThreadPoolExecutor


def handle(item):
    return item * 2


def spawn(item):
    ctx = contextvars.copy_context()
    thread = threading.Thread(target=ctx.run, args=(handle, item))
    thread.start()
    return thread


def fan_out(items):
    ctx = contextvars.copy_context()
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(lambda item: ctx.run(handle, item), items))
