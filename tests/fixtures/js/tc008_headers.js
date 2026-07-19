// Legacy correlation headers only; no W3C header is ever set.
function buildHeaders(req) {
  return {
    'X-Request-ID': req.id,
    'X-B3-TraceId': req.traceId,
  };
}

module.exports = { buildHeaders };
