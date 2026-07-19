"""Rule metadata, finding records, and severity handling.

Every rule the linter can emit is declared exactly once in :data:`RULES`.
Analyzers reference rules by id and never carry their own copies of the
message or documentation link.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

SITE = "https://www.distributed-tracing.com"

#: Severity names ordered from least to most serious.
SEVERITY_ORDER = ("info", "warning", "error")


def severity_rank(name: str) -> int:
    try:
        return SEVERITY_ORDER.index(name)
    except ValueError:
        raise ValueError(
            f"unknown severity {name!r}; expected one of {', '.join(SEVERITY_ORDER)}"
        ) from None


@dataclass(frozen=True)
class Rule:
    id: str
    name: str
    severity: str
    message: str
    url: str

    @property
    def summary(self) -> str:
        return f"{self.id} {self.name}"


def _url(path: str) -> str:
    return f"{SITE}/{path}"


RULES: dict[str, Rule] = {
    rule.id: rule
    for rule in (
        Rule(
            id="TC001",
            name="uninstrumented-http-client",
            severity="warning",
            message=(
                "Outbound HTTP call in a file with no OpenTelemetry instrumentation "
                "import; the request will not carry a traceparent header"
            ),
            url=_url(
                "sdk-implementation-context-propagation/"
                "opentelemetry-sdk-setup-for-backend-services/"
            ),
        ),
        Rule(
            id="TC002",
            name="thread-pool-context-loss",
            severity="error",
            message=(
                "Work handed to a thread or process pool without copying the "
                "active context; spans created in the worker will be orphaned"
            ),
            url=_url(
                "sdk-implementation-context-propagation/"
                "trace-context-in-multi-threaded-environments/"
            ),
        ),
        Rule(
            id="TC003",
            name="fire-and-forget-task",
            severity="warning",
            message=(
                "Task scheduled without being awaited; the parent span may end "
                "before the task runs, detaching its children"
            ),
            url=_url(
                "sdk-implementation-context-propagation/"
                "handling-async-boundaries-in-nodejs-and-python/"
            ),
        ),
        Rule(
            id="TC004",
            name="producer-without-inject",
            severity="error",
            message=(
                "Message published without injecting trace context into headers "
                "or message attributes; the consumer cannot continue the trace"
            ),
            url=_url(
                "baggage-metadata-routing-workflows/"
                "propagating-baggage-across-kafka-and-grpc/"
                "injecting-baggage-into-kafka-message-headers/"
            ),
        ),
        Rule(
            id="TC005",
            name="consumer-without-extract",
            severity="error",
            message=(
                "Messages consumed without extracting trace context from their "
                "headers; every consumed message starts a brand new trace"
            ),
            url=_url(
                "sdk-implementation-context-propagation/"
                "context-propagation-across-service-meshes/"
                "propagating-trace-context-through-kafka-consumers/"
            ),
        ),
        Rule(
            id="TC006",
            name="unmanaged-span",
            severity="warning",
            message=(
                "Span started outside a context manager or active-span callback; "
                "it is never made current and may never be ended"
            ),
            url=_url(
                "sdk-implementation-context-propagation/"
                "auto-instrumentation-vs-manual-span-creation/"
                "manual-span-creation-for-custom-business-logic/"
            ),
        ),
        Rule(
            id="TC007",
            name="dispatch-without-carrier",
            severity="warning",
            message=(
                "Work dispatched to a subprocess or task queue with no propagation "
                "carrier; the trace stops at the process boundary"
            ),
            url=_url(
                "distributed-tracing-fundamentals-architecture/"
                "span-lifecycle-and-parent-child-relationships/"
                "debugging-orphaned-spans-in-async-workflows/"
            ),
        ),
        Rule(
            id="TC008",
            name="legacy-correlation-header",
            severity="info",
            message=(
                "Legacy correlation header used without a W3C traceparent header "
                "anywhere in the file; context will not cross into OTel-aware services"
            ),
            url=_url(
                "distributed-tracing-fundamentals-architecture/"
                "understanding-w3c-tracecontext-propagation/"
                "how-to-implement-w3c-tracecontext-in-legacy-systems/"
            ),
        ),
        Rule(
            id="TC009",
            name="provider-without-propagator",
            severity="warning",
            message=(
                "TracerProvider configured without set_global_textmap(); the global "
                "propagator may not match the format your peers speak"
            ),
            url=_url(
                "distributed-tracing-fundamentals-architecture/"
                "understanding-w3c-tracecontext-propagation/"
            ),
        ),
        Rule(
            id="TC010",
            name="swallowed-exception-in-span",
            severity="warning",
            message=(
                "Exception swallowed inside a span without record_exception() or "
                "set_status(); the span will be reported as successful"
            ),
            url=_url(
                "distributed-tracing-fundamentals-architecture/"
                "span-lifecycle-and-parent-child-relationships/"
            ),
        ),
    )
}

ALL_RULE_IDS = tuple(sorted(RULES))


@dataclass
class Finding:
    """A single rule violation at a concrete source location."""

    rule_id: str
    path: str
    line: int
    column: int = 1
    detail: str = ""
    snippet: str = ""
    end_line: int | None = None

    @property
    def rule(self) -> Rule:
        return RULES[self.rule_id]

    @property
    def severity(self) -> str:
        return self.rule.severity

    @property
    def message(self) -> str:
        if self.detail:
            return f"{self.rule.message} ({self.detail})"
        return self.rule.message

    def fingerprint(self) -> str:
        """Stable identity used by baseline files.

        Deliberately excludes the line number so that unrelated edits above a
        finding do not invalidate the baseline entry.
        """
        return "|".join([self.rule_id, self.path, self.snippet.strip()])

    def to_dict(self) -> dict:
        return {
            "rule": self.rule_id,
            "name": self.rule.name,
            "severity": self.severity,
            "path": self.path,
            "line": self.line,
            "column": self.column,
            "message": self.message,
            "snippet": self.snippet.strip(),
            "url": self.rule.url,
        }


@dataclass
class FileContext:
    """Everything an analyzer needs to know about one source file."""

    path: str
    source: str
    lines: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.lines:
            self.lines = self.source.splitlines()

    def line_text(self, lineno: int) -> str:
        if 1 <= lineno <= len(self.lines):
            return self.lines[lineno - 1]
        return ""


def sort_findings(findings: Iterable[Finding]) -> list[Finding]:
    return sorted(findings, key=lambda f: (f.path, f.line, f.column, f.rule_id))
