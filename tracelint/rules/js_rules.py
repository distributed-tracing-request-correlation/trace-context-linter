"""Heuristic analysis of JavaScript and TypeScript source files.

There is no JS parser in the Python standard library, so this analyzer works on
a comment-masked copy of the source with regular expressions. It is a pattern
matcher, not a type checker: it will miss context loss hidden behind
indirection, and it can misread unusual formatting. Findings from this analyzer
are best read as "look here", not "this is definitely broken".

The comment masker replaces the contents of ``//`` and block comments with
spaces while preserving line and column offsets, so reported positions still
line up with the original file.
"""

from __future__ import annotations

import re

from .base import Finding, FileContext
from .python_rules import _legacy_header_findings

JS_EXTENSIONS = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx", ".mts", ".cts"}

INSTRUMENTATION_RE = re.compile(
    r"@opentelemetry/(?:instrumentation|auto-instrumentations)|registerInstrumentations"
)
HTTP_RE = re.compile(
    r"\b(?:fetch\s*\(|axios\s*\.\s*(?:get|post|put|patch|delete|request)\s*\(|axios\s*\(|"
    r"got\s*\.\s*(?:get|post|put|delete)\s*\(|superagent\s*\.\s*(?:get|post)\s*\(|"
    r"https?\s*\.\s*(?:request|get)\s*\()"
)
WORKER_RE = re.compile(r"new\s+Worker\s*\(")
CONTEXT_BIND_RE = re.compile(r"context\s*\.\s*bind\s*\(|bindContext|AsyncLocalStorage|context\.with\s*\(")
DETACH_RE = re.compile(r"\b(?:setImmediate|process\s*\.\s*nextTick|queueMicrotask|setTimeout)\s*\(")
PRODUCER_RE = re.compile(
    r"\b(?:producer|channel|client|sqs|sns|topic|queue|bus)\w*\s*\.\s*"
    r"(?:send|sendBatch|publish|basicPublish|sendMessage|sendMessageBatch|produce)\s*\("
)
CONSUMER_RE = re.compile(
    r"\b(?:consumer|channel|subscription|sqs|queue)\w*\s*\.\s*"
    r"(?:run|consume|subscribe|basicConsume|receiveMessage|poll|eachMessage)\s*\(|eachMessage\s*:"
)
INJECT_RE = re.compile(r"\binject\s*\(")
EXTRACT_RE = re.compile(r"\bextract\s*\(")
START_SPAN_RE = re.compile(r"\.\s*startSpan\s*\(")
ACTIVE_SPAN_RE = re.compile(r"startActiveSpan\s*\(")
SPAN_END_RE = re.compile(r"\.\s*end\s*\(\s*\)")
PROVIDER_RE = re.compile(r"new\s+(?:Node|Web|Basic)?TracerProvider\s*\(")
PROPAGATOR_RE = re.compile(r"setGlobalPropagator|propagator\s*:")
CHILD_PROCESS_RE = re.compile(
    r"\bchild_process\s*\.\s*(?:spawn|exec|execFile|fork)\s*\(|\b(?:spawn|exec|execFile|fork)\s*\("
)
CHILD_PROCESS_IMPORT_RE = re.compile(r"child_process|node:child_process")
EMPTY_CATCH_RE = re.compile(r"catch\s*(?:\([^)]*\))?\s*\{\s*\}")
SPAN_ERROR_RE = re.compile(r"recordException|setStatus|SpanStatusCode\.ERROR")
SPAN_HINT_RE = re.compile(r"startActiveSpan|startSpan|getActiveSpan|\bspan\b")


def mask_comments(source: str) -> str:
    """Blank out comment bodies while preserving offsets and line breaks."""
    out: list[str] = []
    i = 0
    n = len(source)
    quote: str | None = None
    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""
        if quote:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(nxt)
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch in "\"'`":
            quote = ch
            out.append(ch)
            i += 1
            continue
        if ch == "/" and nxt == "/":
            while i < n and source[i] != "\n":
                out.append(" ")
                i += 1
            continue
        if ch == "/" and nxt == "*":
            while i < n and not (source[i] == "*" and i + 1 < n and source[i + 1] == "/"):
                out.append("\n" if source[i] == "\n" else " ")
                i += 1
            out.append("  ")
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


class JsAnalyzer:
    def __init__(self, ctx: FileContext) -> None:
        self.ctx = ctx
        self.masked = mask_comments(ctx.source)
        self.masked_lines = self.masked.splitlines()
        self.findings: list[Finding] = []

        self.has_instrumentation = bool(INSTRUMENTATION_RE.search(self.masked))
        self.has_inject = bool(INJECT_RE.search(self.masked))
        self.has_extract = bool(EXTRACT_RE.search(self.masked))
        self.has_bind = bool(CONTEXT_BIND_RE.search(self.masked))
        self.imports_child_process = bool(CHILD_PROCESS_IMPORT_RE.search(self.masked))

    def _add(self, rule_id: str, lineno: int, column: int, detail: str) -> None:
        self.findings.append(
            Finding(
                rule_id=rule_id,
                path=self.ctx.path,
                line=lineno,
                column=column + 1,
                detail=detail,
                snippet=self.ctx.line_text(lineno),
            )
        )

    def run(self) -> list[Finding]:
        for index, line in enumerate(self.masked_lines, start=1):
            self._scan_line(index, line)
        self._scan_whole_file()
        self.findings.extend(_legacy_header_findings(self._masked_ctx(), comment_prefix="//"))
        return self.findings

    def _masked_ctx(self) -> FileContext:
        # TC008 runs against masked text so commented-out headers do not count,
        # but snippets are read back from the original file by line number.
        ctx = FileContext(path=self.ctx.path, source=self.masked)
        return ctx

    def _scan_line(self, lineno: int, line: str) -> None:
        if not self.has_instrumentation:
            m = HTTP_RE.search(line)
            if m:
                self._add("TC001", lineno, m.start(), m.group(0).strip().rstrip("("))

        if not self.has_bind:
            m = WORKER_RE.search(line)
            if m:
                self._add("TC002", lineno, m.start(), "new Worker()")
            m = DETACH_RE.search(line)
            if m and SPAN_HINT_RE.search(self.masked):
                self._add("TC003", lineno, m.start(), m.group(0).strip().rstrip("("))

        if not self.has_inject:
            m = PRODUCER_RE.search(line)
            if m:
                self._add("TC004", lineno, m.start(), m.group(0).strip().rstrip("("))
            if self.imports_child_process:
                m = CHILD_PROCESS_RE.search(line)
                if m:
                    self._add("TC007", lineno, m.start(), m.group(0).strip().rstrip("("))

        if not self.has_extract:
            m = CONSUMER_RE.search(line)
            if m:
                self._add("TC005", lineno, m.start(), m.group(0).strip().rstrip("(").rstrip(":"))

        m = START_SPAN_RE.search(line)
        if m and not SPAN_END_RE.search(self.masked):
            self._add("TC006", lineno, m.start(), "startSpan() with no matching end()")

        m = EMPTY_CATCH_RE.search(line)
        if m and SPAN_HINT_RE.search(self.masked) and not SPAN_ERROR_RE.search(self.masked):
            self._add("TC010", lineno, m.start(), "empty catch block")

    def _scan_whole_file(self) -> None:
        m = PROVIDER_RE.search(self.masked)
        if m and not PROPAGATOR_RE.search(self.masked):
            lineno = self.masked.count("\n", 0, m.start()) + 1
            self._add("TC009", lineno, 0, "no setGlobalPropagator() in this file")


def analyze(ctx: FileContext) -> list[Finding]:
    return JsAnalyzer(ctx).run()
