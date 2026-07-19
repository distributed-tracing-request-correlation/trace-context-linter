# tracelint rules

Ten rules, each covering one way a trace gets cut in half. Every rule states what
it matches, why the trace breaks, how to fix it, and where to read more.

Severity is a rough statement of confidence and impact:

| Severity  | Meaning                                                                 |
| --------- | ----------------------------------------------------------------------- |
| `error`   | Context is almost certainly lost, and the fix is well understood.        |
| `warning` | Context is probably lost, but a wrapper elsewhere could be handling it.  |
| `info`    | Worth a look — usually a migration leftover rather than an active bug.   |

| Rule                                     | Severity  | Languages   |
| ---------------------------------------- | --------- | ----------- |
| [TC001](#tc001-uninstrumented-http-client) | `warning` | Python, JS  |
| [TC002](#tc002-thread-pool-context-loss)   | `error`   | Python, JS  |
| [TC003](#tc003-fire-and-forget-task)       | `warning` | Python, JS  |
| [TC004](#tc004-producer-without-inject)    | `error`   | Python, JS  |
| [TC005](#tc005-consumer-without-extract)   | `error`   | Python, JS  |
| [TC006](#tc006-unmanaged-span)             | `warning` | Python, JS  |
| [TC007](#tc007-dispatch-without-carrier)   | `warning` | Python, JS  |
| [TC008](#tc008-legacy-correlation-header)  | `info`    | Python, JS  |
| [TC009](#tc009-provider-without-propagator)| `warning` | Python, JS  |
| [TC010](#tc010-swallowed-exception-in-span)| `warning` | Python, JS  |

---

## TC001 uninstrumented-http-client

**Severity:** `warning`

### What it detects

An outbound HTTP call in a file that never imports an OpenTelemetry
instrumentation module. In Python the analyzer resolves import aliases before
matching, so `import requests as rq; rq.get(...)` is caught as well as the
plain form. Matched calls include `requests.*`, `httpx.*`, `urllib.request.urlopen`,
`http.client.HTTPConnection` and `aiohttp.ClientSession`. In JavaScript it
matches `fetch(`, `axios.*(`, `got.*(`, `http.request(` and friends when the file
contains no `@opentelemetry/instrumentation` import or `registerInstrumentations`
call.

### Why it breaks traces

An uninstrumented client sends no `traceparent` header. The receiving service
sees a request with no incoming context, starts a root span, and you end up with
two disconnected traces where there should be one. Nothing errors; the trace
just quietly stops at the network hop.

### How to fix

```python
# Before
import requests

def fetch_user(user_id):
    return requests.get(f"https://users.internal/{user_id}", timeout=5).json()
```

```python
# After — the instrumentor adds traceparent to every outgoing request
import requests
from opentelemetry.instrumentation.requests import RequestsInstrumentor

RequestsInstrumentor().instrument()

def fetch_user(user_id):
    return requests.get(f"https://users.internal/{user_id}", timeout=5).json()
```

If you prefer manual control, inject the carrier yourself:

```python
from opentelemetry.propagate import inject

headers = {}
inject(headers)
requests.get(url, headers=headers, timeout=5)
```

### False positives

Instrumentation is often registered once at process start-up, in a different
file from the call sites. If that is your layout, silence the rule for the
affected files with an `exclude` glob or `--ignore TC001`, and keep an eye on the
bootstrap file instead.

### Further reading

[OpenTelemetry SDK setup for backend services](https://www.distributed-tracing.com/sdk-implementation-context-propagation/opentelemetry-sdk-setup-for-backend-services/)

---

## TC002 thread-pool-context-loss

**Severity:** `error`

### What it detects

Work handed to another thread or process without the active context going with
it: `threading.Thread(target=...)`, `Executor.submit(...)`, `Executor.map(...)`,
`ProcessPoolExecutor(...)`, and `new Worker(...)` in Node. The rule stays quiet
if the file calls `contextvars.copy_context()`, `context.attach()`,
`set_span_in_context()`, or the Node equivalents (`context.bind`, `context.with`,
`AsyncLocalStorage`).

### Why it breaks traces

OpenTelemetry's Python context lives in a `contextvars.ContextVar`. A new thread
starts with a *fresh, empty* context — it does not inherit the caller's. Spans
created inside the worker therefore have no parent and surface as separate root
traces. This is the single most common cause of orphaned spans in threaded
Python services.

### How to fix

```python
# Before
import threading

def spawn(item):
    threading.Thread(target=handle, args=(item,)).start()
```

```python
# After — copy the caller's context and run the worker inside it
import contextvars
import threading

def spawn(item):
    ctx = contextvars.copy_context()
    threading.Thread(target=ctx.run, args=(handle, item)).start()
```

The same trick works for executors:

```python
ctx = contextvars.copy_context()
pool.submit(ctx.run, handle, item)
```

Note that `ProcessPoolExecutor` cannot copy context this way at all — a separate
process shares no memory. Serialise the context into the arguments with
`inject()` and re-`extract()` it in the child, exactly as you would across a
network hop.

### Further reading

[Trace context in multi-threaded environments](https://www.distributed-tracing.com/sdk-implementation-context-propagation/trace-context-in-multi-threaded-environments/)

---

## TC003 fire-and-forget-task

**Severity:** `warning`

### What it detects

`asyncio.create_task(...)` or `asyncio.ensure_future(...)` whose result is
discarded, or assigned to a name that is never awaited anywhere in the file; any
`loop.run_in_executor(...)`; and, in Node, `setImmediate` / `process.nextTick` /
`queueMicrotask` / `setTimeout` in a file that also works with spans and does not
bind context.

### Why it breaks traces

A detached task keeps a reference to the context that was active when it was
created. If the request handler finishes first — which is exactly what
"fire and forget" means — the parent span ends before the child does. Depending
on your backend the child span is then dropped, reparented to nothing, or
attached to a trace that has already been exported and assembled.

`run_in_executor` has the additional problem of TC002: the callable runs on a
thread-pool thread with an empty context.

### How to fix

Keep the task inside the lifetime of the span that owns it:

```python
# Before
async def handle_request(event):
    asyncio.create_task(audit(event))
    return "ok"
```

```python
# After — the span cannot end before its children
async def handle_request(event):
    task = asyncio.create_task(audit(event))
    await task
    return "ok"
```

If the work genuinely must outlive the request, give it its own root span and
link it back to the originating trace, rather than leaving it as a dangling
child:

```python
from opentelemetry import trace

link = trace.Link(trace.get_current_span().get_span_context())
asyncio.create_task(audit(event, link=link))
```

For `run_in_executor`, wrap the callable in a copied context:

```python
ctx = contextvars.copy_context()
await loop.run_in_executor(None, ctx.run, blocking_call, arg)
```

### Further reading

[Handling async boundaries in Node.js and Python](https://www.distributed-tracing.com/sdk-implementation-context-propagation/handling-async-boundaries-in-nodejs-and-python/)

---

## TC004 producer-without-inject

**Severity:** `error`

### What it detects

A message published to a broker with no context injection in the enclosing
function. Matched method names are `send`, `send_message(s)`, `basic_publish`,
`publish`, `produce` and `send_and_wait`, on a receiver whose name looks like a
producer, channel, topic, queue or bus — or in a file that imports a messaging
library (`kafka`, `confluent_kafka`, `aiokafka`, `pika`, `boto3`, `nats`,
`google.cloud.pubsub`, `azure.servicebus`).

### Why it breaks traces

Unlike HTTP, message brokers have no ambient header the SDK can fill in for you.
If you do not put `traceparent` into the message headers or attributes yourself,
the consumer has nothing to continue from, and every message becomes the root of
its own trace. Producer-side latency and consumer-side processing then appear as
unrelated traces with no way to join them.

### How to fix

```python
# Before
producer.send("orders", value=order)
```

```python
# After
from opentelemetry.propagate import inject

carrier = {}
inject(carrier)                       # writes traceparent (and baggage)
headers = [(k, v.encode()) for k, v in carrier.items()]
producer.send("orders", value=order, headers=headers)
```

For SQS, use message attributes:

```python
carrier = {}
inject(carrier)
sqs.send_message(
    QueueUrl=queue_url,
    MessageBody=body,
    MessageAttributes={
        key: {"DataType": "String", "StringValue": value}
        for key, value in carrier.items()
    },
)
```

### Further reading

[Injecting baggage into Kafka message headers](https://www.distributed-tracing.com/baggage-metadata-routing-workflows/propagating-baggage-across-kafka-and-grpc/injecting-baggage-into-kafka-message-headers/)

---

## TC005 consumer-without-extract

**Severity:** `error`

### What it detects

A consume loop or consumer callback in a file that never calls `extract(`.
That covers `for message in consumer:`, `basic_consume`, `receive_message(s)`,
`poll`, `getmany` and `consume` in Python, and `consumer.run`, `eachMessage`,
`subscribe`, `basicConsume` and `receiveMessage` in Node.

### Why it breaks traces

This is the mirror image of TC004. Even when the producer does its job, the
consumer must read `traceparent` back out of the message and make it the parent
of its processing span. Without `extract`, the header arrives and is thrown away.

### How to fix

```python
# Before
for message in consumer:
    process(message.value)
```

```python
# After
from opentelemetry import trace
from opentelemetry.propagate import extract

tracer = trace.get_tracer(__name__)

for message in consumer:
    carrier = {k: v.decode() for k, v in (message.headers or [])}
    context = extract(carrier)
    with tracer.start_as_current_span("process orders", context=context):
        process(message.value)
```

Note the span kind: consumer spans should be created with
`kind=trace.SpanKind.CONSUMER` so backends render the queue hop correctly.

### Further reading

[Propagating trace context through Kafka consumers](https://www.distributed-tracing.com/sdk-implementation-context-propagation/context-propagation-across-service-meshes/propagating-trace-context-through-kafka-consumers/)

---

## TC006 unmanaged-span

**Severity:** `warning`

### What it detects

`tracer.start_span(...)` outside a `with` statement and not handed to
`use_span(...)`. In JavaScript, `tracer.startSpan(...)` in a file with no
matching `.end()` call.

### Why it breaks traces

`start_span` creates a span but does **not** make it current and does **not**
register any cleanup. Two things follow. First, unless you call `span.end()` on
every path, including exceptions, the span is never exported — it simply vanishes.
Second, because it is not current, anything created underneath it (a child span,
an instrumented HTTP call, a log correlation lookup) will not see it as the
parent and will attach to whatever *is* current instead.

`start_as_current_span` is a context manager that solves both problems.

### How to fix

```python
# Before
def charge(order):
    span = tracer.start_span("charge")
    span.set_attribute("order.id", order["id"])
    return order["total"]        # span is never ended
```

```python
# After
def charge(order):
    with tracer.start_as_current_span("charge") as span:
        span.set_attribute("order.id", order["id"])
        return order["total"]
```

When you genuinely need to start a span in one place and end it in another — a
long-lived operation spanning callbacks, say — keep `start_span`, but pair it
with `use_span` where the work happens and end it explicitly in a `finally`:

```python
from opentelemetry.trace import use_span

span = tracer.start_span("upload")
with use_span(span, end_on_exit=True):
    do_work()
```

### Further reading

[Manual span creation for custom business logic](https://www.distributed-tracing.com/sdk-implementation-context-propagation/auto-instrumentation-vs-manual-span-creation/manual-span-creation-for-custom-business-logic/)

---

## TC007 dispatch-without-carrier

**Severity:** `warning`

### What it detects

Work pushed across a process boundary with no propagation carrier in sight:
`subprocess.run/Popen/call/check_output`, `os.system`, Celery's `.delay()` and
`.apply_async()`, `send_task`, `enqueue`, and Node's `child_process.spawn/exec/fork`.
The rule is silent if the file calls `inject(`.

### Why it breaks traces

A new process gets a new memory space and therefore a new, empty OpenTelemetry
context. The only way context survives is if you serialise it into something the
child reads: an environment variable, a CLI argument, or a task header. Celery
in particular looks like an in-process call at the call site, which makes the
boundary easy to forget.

### How to fix

For a subprocess, pass the carrier through the environment:

```python
import os
import subprocess

from opentelemetry.propagate import inject

env = os.environ.copy()
inject(env)                       # sets TRACEPARENT-style keys
subprocess.run(["./report.sh"], env=env, check=True)
```

The child then re-establishes the context:

```python
from opentelemetry.propagate import extract

context = extract(os.environ)
with tracer.start_as_current_span("report", context=context):
    ...
```

For Celery, the officially supported route is the instrumentation package, which
injects and extracts task headers for you:

```python
from opentelemetry.instrumentation.celery import CeleryInstrumentor

CeleryInstrumentor().instrument()
reconcile.delay(order_id)         # headers now carry traceparent
```

### Further reading

[Debugging orphaned spans in async workflows](https://www.distributed-tracing.com/distributed-tracing-fundamentals-architecture/span-lifecycle-and-parent-child-relationships/debugging-orphaned-spans-in-async-workflows/)

---

## TC008 legacy-correlation-header

**Severity:** `info`

### What it detects

A string literal naming a legacy correlation header — `X-Request-ID`,
`X-Correlation-ID`, `X-B3-TraceId`, `X-B3-SpanId`, `X-Amzn-Trace-Id` and
relatives — in a file that mentions neither `traceparent`, `tracestate`, nor
`TraceContextTextMapPropagator`. Comments are excluded from the match.

### Why it breaks traces

Legacy headers are not wrong, but they are not interoperable. A service that
only forwards `X-Request-ID` cannot be joined to a trace by an OTel-aware peer,
because nothing in the request carries a W3C-formatted trace and span id. In a
mixed estate this produces traces that stop precisely at the boundary of the
older services.

### How to fix

Keep the legacy header for anything that still reads it, and add W3C context
alongside it. The two coexist happily.

```python
# Before
def build_headers(request):
    return {"X-Request-ID": request.headers.get("X-Request-ID")}
```

```python
# After
from opentelemetry.propagate import inject

def build_headers(request):
    headers = {"X-Request-ID": request.headers.get("X-Request-ID")}
    inject(headers)               # adds traceparent / tracestate
    return headers
```

If your estate speaks B3, configure a composite propagator globally rather than
hand-rolling header copies, so both formats are read and written everywhere:

```python
from opentelemetry.propagate import set_global_textmap
from opentelemetry.propagators.b3 import B3MultiFormat
from opentelemetry.propagators.composite import CompositePropagator
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

set_global_textmap(CompositePropagator([TraceContextTextMapPropagator(), B3MultiFormat()]))
```

### Further reading

[How to implement W3C TraceContext in legacy systems](https://www.distributed-tracing.com/distributed-tracing-fundamentals-architecture/understanding-w3c-tracecontext-propagation/how-to-implement-w3c-tracecontext-in-legacy-systems/)

---

## TC009 provider-without-propagator

**Severity:** `warning`

### What it detects

A `TracerProvider(...)` constructed in a file that never calls
`set_global_textmap(...)`; in Node, `new NodeTracerProvider(...)` with no
`setGlobalPropagator` and no `propagator:` option.

### Why it breaks traces

Configuring the provider gets spans created and exported. It says nothing about
the wire format used to hand context to the next service. The SDK default is
W3C TraceContext plus baggage, which is usually right — but the moment you have a
peer speaking B3 or Jaeger, or a gateway that only forwards specific headers, an
unset propagator means the two ends silently disagree and every hop starts a new
trace.

Setting it explicitly also documents the contract for the next reader.

### How to fix

```python
# Before
provider = TracerProvider()
trace.set_tracer_provider(provider)
```

```python
# After
from opentelemetry.baggage.propagation import W3CBaggagePropagator
from opentelemetry.propagate import set_global_textmap
from opentelemetry.propagators.composite import CompositePropagator
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator

provider = TracerProvider()
trace.set_tracer_provider(provider)
set_global_textmap(
    CompositePropagator([TraceContextTextMapPropagator(), W3CBaggagePropagator()])
)
```

### Further reading

[Understanding W3C TraceContext propagation](https://www.distributed-tracing.com/distributed-tracing-fundamentals-architecture/understanding-w3c-tracecontext-propagation/)

---

## TC010 swallowed-exception-in-span

**Severity:** `warning`

### What it detects

An `except` handler, lexically inside a `with tracer.start_as_current_span(...)`
block, whose body only passes, continues, or logs — with no `record_exception`,
no `set_status`, and no re-raise. In JavaScript, an empty `catch {}` in a file
that works with spans and never calls `recordException` or `setStatus`.

Handlers outside a span block are ignored: swallowing an exception is a normal
thing to do, it just should not be invisible to the trace.

### Why it breaks traces

A span whose status is never set is reported as `UNSET`, which every backend
renders as "fine". The request took the failure path, possibly returned a
degraded response, and the trace shows a clean green bar. Error-rate alerts
derived from span status will not fire, and the trace is useless for the
post-incident question "where did this go wrong?".

### How to fix

```python
# Before
with tracer.start_as_current_span("settle"):
    try:
        return order["total"] / order["count"]
    except ZeroDivisionError:
        pass
```

```python
# After
from opentelemetry.trace import Status, StatusCode

with tracer.start_as_current_span("settle") as span:
    try:
        return order["total"] / order["count"]
    except ZeroDivisionError as exc:
        span.record_exception(exc)
        span.set_status(Status(StatusCode.ERROR, "order has no line items"))
        return 0
```

`record_exception` attaches the stack trace as a span event; `set_status` is
what makes the span show up as failed in queries and RED metrics. Set both.

### Further reading

[Span lifecycle and parent/child relationships](https://www.distributed-tracing.com/distributed-tracing-fundamentals-architecture/span-lifecycle-and-parent-child-relationships/)
