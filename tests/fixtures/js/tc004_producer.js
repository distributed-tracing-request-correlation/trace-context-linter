// Kafka producer with no propagation.inject call.
const { Kafka } = require('kafkajs');

const kafka = new Kafka({ brokers: ['localhost:9092'] });
const producer = kafka.producer();

async function emit(order) {
  await producer.send({ topic: 'orders', messages: [{ value: JSON.stringify(order) }] });
}

module.exports = { emit };
