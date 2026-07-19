// Failure hidden from the active span.
const { trace } = require('@opentelemetry/api');

const tracer = trace.getTracer('billing');

function settle(order) {
  return tracer.startActiveSpan('settle', (span) => {
    try {
      return order.total / order.count;
    } catch (err) {}
    return 0;
  });
}

module.exports = { settle };
