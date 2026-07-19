"""The same checkout service with every boundary carrying trace context.

    python -m tracelint examples/checkout_service_fixed
    # No trace-context issues found in 2 file(s).
"""

import contextvars
import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor

import requests
from kafka import KafkaProducer
from opentelemetry import trace
from opentelemetry.instrumentation.requests import RequestsInstrumentor
from opentelemetry.propagate import inject, set_global_textmap
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.trace import Status, StatusCode
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

tracer = trace.get_tracer(__name__)
producer = KafkaProducer(bootstrap_servers="localhost:9092")
pool = ThreadPoolExecutor(max_workers=8)


def configure_tracing():
    provider = TracerProvider()
    trace.set_tracer_provider(provider)
    set_global_textmap(TraceContextTextMapPropagator())
    RequestsInstrumentor().instrument()
    return provider


def reserve_stock(order):
    # Instrumented by RequestsInstrumentor: traceparent is added automatically.
    return requests.post("https://inventory.internal/reserve", json=order, timeout=5)


def charge_card(order):
    with tracer.start_as_current_span("charge-card") as span:
        span.set_attribute("order.id", order["id"])
        return {"status": "ok"}


def notify(order):
    carrier = {}
    inject(carrier)
    headers = [(key, value.encode()) for key, value in carrier.items()]
    producer.send("order-events", value=order, headers=headers)


def run_receipt(order):
    env = {}
    inject(env)
    subprocess.run(["./receipt.sh", order["id"]], env=env, check=False)


def checkout(order):
    with tracer.start_as_current_span("checkout") as span:
        try:
            reserve_stock(order)
        except requests.RequestException as exc:
            span.record_exception(exc)
            span.set_status(Status(StatusCode.ERROR))

        ctx = contextvars.copy_context()
        pool.submit(ctx.run, charge_card, order)
        threading.Thread(target=ctx.run, args=(notify, order)).start()
        run_receipt(order)
    return {"order": order["id"]}
