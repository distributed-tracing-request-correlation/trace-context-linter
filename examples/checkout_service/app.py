"""A small, deliberately flawed checkout service.

Run the linter against it to see every stage of a request losing context:

    python -m tracelint examples/checkout_service
"""

import subprocess
import threading
from concurrent.futures import ThreadPoolExecutor

import requests
from kafka import KafkaProducer
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider

tracer = trace.get_tracer(__name__)
producer = KafkaProducer(bootstrap_servers="localhost:9092")
pool = ThreadPoolExecutor(max_workers=8)


def configure_tracing():
    provider = TracerProvider()
    trace.set_tracer_provider(provider)
    return provider


def reserve_stock(order):
    return requests.post("https://inventory.internal/reserve", json=order, timeout=5)


def charge_card(order):
    span = tracer.start_span("charge-card")
    span.set_attribute("order.id", order["id"])
    return {"status": "ok"}


def notify(order):
    producer.send("order-events", value=order)


def checkout(order):
    with tracer.start_as_current_span("checkout"):
        try:
            reserve_stock(order)
        except requests.RequestException:
            pass
        pool.submit(charge_card, order)
        threading.Thread(target=notify, args=(order,)).start()
        subprocess.run(["./receipt.sh", order["id"]], check=False)
    return {"order": order["id"]}
