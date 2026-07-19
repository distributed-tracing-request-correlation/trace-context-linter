"""Producer injects and consumer extracts W3C trace context."""

from kafka import KafkaConsumer, KafkaProducer
from opentelemetry import trace
from opentelemetry.propagate import extract, inject

tracer = trace.get_tracer(__name__)
producer = KafkaProducer(bootstrap_servers="localhost:9092")
consumer = KafkaConsumer("orders", bootstrap_servers="localhost:9092")


def emit_order(order):
    carrier = {}
    inject(carrier)
    headers = [(key, value.encode()) for key, value in carrier.items()]
    producer.send("orders", value=order, headers=headers)


def run():
    for message in consumer:
        carrier = {key: value.decode() for key, value in message.headers}
        context = extract(carrier)
        with tracer.start_as_current_span("consume orders", context=context):
            handle(message.value)


def handle(value):
    return value
