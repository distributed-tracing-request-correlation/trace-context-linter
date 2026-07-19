// Consumer that never extracts incoming headers.
const { Kafka } = require('kafkajs');

const kafka = new Kafka({ brokers: ['localhost:9092'] });
const consumer = kafka.consumer({ groupId: 'billing' });

async function start() {
  await consumer.run({
    eachMessage: async ({ message }) => {
      handle(message.value);
    },
  });
}

function handle(value) {
  return value;
}

module.exports = { start };
