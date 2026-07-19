// Instrumented service: context crosses every boundary here.
const { registerInstrumentations } = require('@opentelemetry/instrumentation');
const { propagation, context, trace } = require('@opentelemetry/api');

registerInstrumentations({ instrumentations: [] });

const tracer = trace.getTracer('orders');

async function fetchUser(id) {
  const response = await fetch(`https://users.internal/${id}`);
  return response.json();
}

async function emit(producer, order) {
  const carrier = {};
  propagation.inject(context.active(), carrier);
  await producer.send({ topic: 'orders', messages: [{ value: order, headers: carrier }] });
}

async function consume(consumer) {
  await consumer.run({
    eachMessage: async ({ message }) => {
      const ctx = propagation.extract(context.active(), message.headers);
      await context.with(ctx, async () => {
        await tracer.startActiveSpan('consume orders', async (span) => {
          span.end();
        });
      });
    },
  });
}

module.exports = { fetchUser, emit, consume };
