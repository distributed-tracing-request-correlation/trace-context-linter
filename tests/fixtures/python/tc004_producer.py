"""Kafka and SQS producers with no context injection."""

import boto3
from kafka import KafkaProducer

producer = KafkaProducer(bootstrap_servers="localhost:9092")
sqs = boto3.client("sqs")


def emit_order(order):
    producer.send("orders", value=order)


def enqueue(order):
    sqs.send_message(QueueUrl="https://queue", MessageBody=str(order))
