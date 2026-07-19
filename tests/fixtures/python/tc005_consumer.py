"""Consumer loop with no context extraction."""

import pika
from kafka import KafkaConsumer

consumer = KafkaConsumer("orders", bootstrap_servers="localhost:9092")


def run():
    for message in consumer:
        process(message.value)


def process(value):
    return value


def run_rabbit(channel):
    channel.basic_consume(queue="orders", on_message_callback=process)
