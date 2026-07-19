// Span started manually and never ended.
const { trace } = require('@opentelemetry/api');

const tracer = trace.getTracer('billing');

function charge(order) {
  const span = tracer.startSpan('charge');
  span.setAttribute('order.id', order.id);
  return order.total;
}

module.exports = { charge };
