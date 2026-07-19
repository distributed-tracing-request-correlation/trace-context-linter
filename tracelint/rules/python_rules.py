"""AST-based analysis of Python source files.

Everything in this module works off the standard library ``ast`` module, so the
structural rules (which call is where, what is inside which ``with`` block) are
exact rather than guessed. The judgement calls -- "is trace context being
propagated here?" -- remain heuristics, and are documented as such in
``docs/rules.md``.
"""

from __future__ import annotations

import ast
import re

from .base import Finding, FileContext

# --- call signature tables -------------------------------------------------

HTTP_CALLS = {
    "requests.get",
    "requests.post",
    "requests.put",
    "requests.patch",
    "requests.delete",
    "requests.head",
    "requests.options",
    "requests.request",
    "requests.Session",
    "httpx.get",
    "httpx.post",
    "httpx.put",
    "httpx.patch",
    "httpx.delete",
    "httpx.request",
    "httpx.stream",
    "httpx.Client",
    "httpx.AsyncClient",
    "urllib.request.urlopen",
    "urllib.request.Request",
    "http.client.HTTPConnection",
    "http.client.HTTPSConnection",
    "aiohttp.ClientSession",
}

INSTRUMENTATION_MARKERS = (
    "opentelemetry.instrumentation",
    "opentelemetry_instrumentation",
)

THREAD_CALLS = {"threading.Thread"}
EXECUTOR_TYPES = {
    "ThreadPoolExecutor",
    "ProcessPoolExecutor",
    "concurrent.futures.ThreadPoolExecutor",
    "concurrent.futures.ProcessPoolExecutor",
}
CONTEXT_COPY_CALLS = {
    "contextvars.copy_context",
    "copy_context",
    "attach",
    "context.attach",
    "otel_context.attach",
    "set_span_in_context",
    "with_current_context",
}

ASYNC_SPAWN_CALLS = {
    "asyncio.create_task",
    "asyncio.ensure_future",
    "create_task",
    "ensure_future",
}
ASYNC_SPAWN_METHODS = {"create_task", "run_in_executor"}

PRODUCER_METHODS = {
    "send",
    "send_message",
    "send_messages",
    "basic_publish",
    "publish",
    "produce",
    "send_and_wait",
}
MESSAGING_MARKERS = (
    "kafka",
    "confluent_kafka",
    "aiokafka",
    "pika",
    "boto3",
    "botocore",
    "google.cloud.pubsub",
    "azure.servicebus",
    "nats",
    "redis",
    "celery",
)

CONSUMER_METHODS = {
    "basic_consume",
    "consume",
    "receive_message",
    "receive_messages",
    "poll",
    "getmany",
}
CONSUMER_NAME_RE = re.compile(r"consumer|subscriber|subscription|queue|messages", re.I)

INJECT_CALLS = {"inject", "propagator.inject", "propagate.inject", "TraceContextTextMapPropagator"}
EXTRACT_CALLS = {"extract", "propagator.extract", "propagate.extract"}

SUBPROCESS_CALLS = {
    "subprocess.run",
    "subprocess.Popen",
    "subprocess.call",
    "subprocess.check_call",
    "subprocess.check_output",
    "os.system",
    "os.execv",
}
TASK_DISPATCH_METHODS = {"delay", "apply_async", "send_task", "enqueue"}

LEGACY_HEADER_RE = re.compile(
    r"""["']((?:x[-_])(?:request[-_]id|correlation[-_]id|b3(?:[-_][a-z]+)?|trace[-_]id|span[-_]id|amzn[-_]trace[-_]id))["']""",
    re.IGNORECASE,
)
TRACEPARENT_RE = re.compile(r"traceparent|tracestate|TraceContextTextMapPropagator", re.IGNORECASE)

SPAN_CONTEXT_RE = re.compile(r"start_as_current_span|start_span|use_span|get_current_span")
SPAN_ERROR_RE = re.compile(r"record_exception|set_status|StatusCode\.ERROR|Status\(")


def dotted(node: ast.AST) -> str | None:
    """Return the dotted source name of an attribute/name chain, if any."""
    parts: list[str] = []
    cur = node
    while isinstance(cur, ast.Attribute):
        parts.append(cur.attr)
        cur = cur.value
    if isinstance(cur, ast.Name):
        parts.append(cur.id)
        return ".".join(reversed(parts))
    return None


class _ImportTable:
    """Maps local names back to their fully qualified import paths."""

    def __init__(self) -> None:
        self.aliases: dict[str, str] = {}
        self.modules: list[str] = []

    def add_import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.modules.append(alias.name)
            local = alias.asname or alias.name.split(".")[0]
            target = alias.name if alias.asname else alias.name.split(".")[0]
            self.aliases[local] = target

    def add_import_from(self, node: ast.ImportFrom) -> None:
        module = node.module or ""
        self.modules.append(module)
        for alias in node.names:
            local = alias.asname or alias.name
            self.aliases[local] = f"{module}.{alias.name}" if module else alias.name

    def resolve(self, name: str | None) -> str | None:
        if not name:
            return None
        head, _, rest = name.partition(".")
        base = self.aliases.get(head)
        if base is None:
            return name
        return f"{base}.{rest}" if rest else base

    def has_instrumentation(self) -> bool:
        return any(
            marker in module
            for module in self.modules
            for marker in INSTRUMENTATION_MARKERS
        ) or any(
            marker in target
            for target in self.aliases.values()
            for marker in INSTRUMENTATION_MARKERS
        )

    def mentions_messaging(self) -> bool:
        return any(
            marker in module.lower()
            for module in self.modules
            for marker in MESSAGING_MARKERS
        )


class _CallCollector(ast.NodeVisitor):
    """First pass: gather import table and a flat inventory of call names."""

    def __init__(self) -> None:
        self.imports = _ImportTable()
        self.call_names: set[str] = set()
        self.attr_names: set[str] = set()
        self.plain_names: set[str] = set()
        self.awaited: set[str] = set()

    def visit_Import(self, node: ast.Import) -> None:
        self.imports.add_import(node)
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        self.imports.add_import_from(node)
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        name = dotted(node.func)
        if name:
            self.call_names.add(name)
        if isinstance(node.func, ast.Attribute):
            self.attr_names.add(node.func.attr)
        elif isinstance(node.func, ast.Name):
            self.plain_names.add(node.func.id)
        self.generic_visit(node)

    def visit_Await(self, node: ast.Await) -> None:
        for sub in ast.walk(node.value):
            if isinstance(sub, ast.Name):
                self.awaited.add(sub.id)
        self.generic_visit(node)


def _names_in(node: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def _calls_in(node: ast.AST) -> set[str]:
    found: set[str] = set()
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            name = dotted(sub.func)
            if name:
                found.add(name)
            if isinstance(sub.func, ast.Attribute):
                found.add(sub.func.attr)
            elif isinstance(sub.func, ast.Name):
                found.add(sub.func.id)
    return found


class PythonAnalyzer(ast.NodeVisitor):
    def __init__(self, ctx: FileContext, tree: ast.Module) -> None:
        self.ctx = ctx
        self.tree = tree
        self.findings: list[Finding] = []

        collector = _CallCollector()
        collector.visit(tree)
        self.imports = collector.imports
        self.call_names = collector.call_names
        self.attr_names = collector.attr_names
        self.plain_names = collector.plain_names
        self.awaited = collector.awaited

        self.file_injects = bool(
            (self.call_names | self.attr_names | self.plain_names) & INJECT_CALLS
        )
        self.file_extracts = bool(
            (self.call_names | self.attr_names | self.plain_names) & EXTRACT_CALLS
        )
        self.file_copies_context = bool(
            (self.call_names | self.attr_names | self.plain_names) & CONTEXT_COPY_CALLS
        )
        self.uses_executor = any(
            executor.split(".")[-1] in (self.plain_names | self.attr_names | _names_in(tree))
            for executor in EXECUTOR_TYPES
        )
        self._span_with_stack: list[ast.AST] = []
        self._func_stack: list[ast.AST] = []

    # -- helpers ------------------------------------------------------------

    def _add(self, rule_id: str, node: ast.AST, detail: str = "") -> None:
        line = getattr(node, "lineno", 1)
        self.findings.append(
            Finding(
                rule_id=rule_id,
                path=self.ctx.path,
                line=line,
                column=getattr(node, "col_offset", 0) + 1,
                detail=detail,
                snippet=self.ctx.line_text(line),
                end_line=getattr(node, "end_lineno", None),
            )
        )

    def _enclosing_function(self) -> ast.AST | None:
        return self._func_stack[-1] if self._func_stack else None

    def _function_calls(self) -> set[str]:
        func = self._enclosing_function()
        if func is None:
            return self.call_names | self.attr_names | self.plain_names
        return _calls_in(func)

    def _propagates_nearby(self, names: set[str]) -> bool:
        return bool(self._function_calls() & names)

    # -- traversal ----------------------------------------------------------

    def run(self) -> list[Finding]:
        self.visit(self.tree)
        self._check_module_level()
        return self.findings

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._func_stack.append(node)
        self.generic_visit(node)
        self._func_stack.pop()

    visit_AsyncFunctionDef = visit_FunctionDef  # type: ignore[assignment]

    def visit_With(self, node: ast.With) -> None:
        span_ctx = any(
            SPAN_CONTEXT_RE.search(ast.unparse(item.context_expr))
            for item in node.items
        )
        if span_ctx:
            self._span_with_stack.append(node)
        self.generic_visit(node)
        if span_ctx:
            self._span_with_stack.pop()

    visit_AsyncWith = visit_With  # type: ignore[assignment]

    def visit_Call(self, node: ast.Call) -> None:
        raw = dotted(node.func)
        resolved = self.imports.resolve(raw)
        attr = node.func.attr if isinstance(node.func, ast.Attribute) else None

        self._check_http(node, resolved)
        self._check_threads(node, resolved, attr)
        self._check_async(node, resolved, attr)
        self._check_messaging(node, attr)
        self._check_span_management(node, resolved, attr)
        self._check_dispatch(node, resolved, attr)

        self.generic_visit(node)

    def visit_ExceptHandler(self, node: ast.ExceptHandler) -> None:
        self._check_swallowed(node)
        self.generic_visit(node)

    def visit_For(self, node: ast.For) -> None:
        self._check_consumer_loop(node)
        self.generic_visit(node)

    visit_AsyncFor = visit_For  # type: ignore[assignment]

    # -- rules --------------------------------------------------------------

    def _check_http(self, node: ast.Call, resolved: str | None) -> None:
        if not resolved or resolved not in HTTP_CALLS:
            return
        if self.imports.has_instrumentation():
            return
        self._add("TC001", node, f"{resolved}()")

    def _check_threads(self, node: ast.Call, resolved: str | None, attr: str | None) -> None:
        if self.file_copies_context:
            return
        if resolved in THREAD_CALLS:
            has_target = any(kw.arg == "target" for kw in node.keywords) or bool(node.args)
            if has_target:
                self._add("TC002", node, "threading.Thread(target=...)")
            return
        if resolved and resolved.split(".")[-1] in {"ProcessPoolExecutor", "ThreadPoolExecutor"}:
            # The constructor alone is harmless; flag it only when nothing in the
            # file restores context and the pool is actually submitted to.
            if "submit" in self.attr_names or "map" in self.attr_names:
                return  # the submit/map site is reported instead
            self._add("TC002", node, resolved.split(".")[-1])
            return
        if attr in {"submit", "map"} and self.uses_executor:
            self._add("TC002", node, f"executor.{attr}()")

    def _check_async(self, node: ast.Call, resolved: str | None, attr: str | None) -> None:
        is_spawn = (resolved in ASYNC_SPAWN_CALLS) or (attr in ASYNC_SPAWN_METHODS)
        if not is_spawn:
            return
        if attr == "run_in_executor":
            self._add("TC003", node, "loop.run_in_executor()")
            return
        parent = self._parent_of(node)
        if isinstance(parent, ast.Expr):
            self._add("TC003", node, "task result discarded")
            return
        if isinstance(parent, ast.Assign) and len(parent.targets) == 1:
            target = parent.targets[0]
            if isinstance(target, ast.Name) and target.id not in self.awaited:
                self._add("TC003", node, f"task {target.id!r} is never awaited")

    def _check_messaging(self, node: ast.Call, attr: str | None) -> None:
        if attr in PRODUCER_METHODS and self._looks_like_messaging(node):
            if not self._propagates_nearby(INJECT_CALLS):
                self._add("TC004", node, f"{attr}()")
        if attr in CONSUMER_METHODS and self._looks_like_messaging(node):
            if not self.file_extracts:
                self._add("TC005", node, f"{attr}()")

    def _check_consumer_loop(self, node: ast.For) -> None:
        if self.file_extracts:
            return
        source = ast.unparse(node.iter)
        if not CONSUMER_NAME_RE.search(source):
            return
        if not (self.imports.mentions_messaging() or "consumer" in source.lower()):
            return
        self._add("TC005", node, f"for ... in {source}")

    def _check_span_management(self, node: ast.Call, resolved: str | None, attr: str | None) -> None:
        name = attr or (resolved.split(".")[-1] if resolved else None)
        if name != "start_span":
            return
        parent = self._parent_of(node)
        if isinstance(parent, ast.withitem):
            return
        if isinstance(parent, ast.Call):
            outer = dotted(parent.func) or ""
            if outer.split(".")[-1] in {"use_span", "start_as_current_span"}:
                return
        # start_span assigned to a name that is later passed to use_span is fine.
        if isinstance(parent, ast.Assign) and len(parent.targets) == 1:
            target = parent.targets[0]
            if isinstance(target, ast.Name) and self._name_used_with(target.id, "use_span"):
                return
        self._add("TC006", node, "start_span()")

    def _check_dispatch(self, node: ast.Call, resolved: str | None, attr: str | None) -> None:
        if resolved in SUBPROCESS_CALLS:
            if self.file_injects:
                return
            self._add("TC007", node, f"{resolved}()")
            return
        if attr in TASK_DISPATCH_METHODS:
            if self._propagates_nearby(INJECT_CALLS):
                return
            if not self._mentions_task_queue(node):
                return
            self._add("TC007", node, f".{attr}()")

    def _check_swallowed(self, node: ast.ExceptHandler) -> None:
        if not self._span_with_stack:
            return
        body_is_noop = all(
            isinstance(stmt, ast.Pass)
            or (isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Constant))
            or isinstance(stmt, ast.Continue)
            for stmt in node.body
        )
        if not body_is_noop:
            source = ast.unparse(ast.Module(body=node.body, type_ignores=[]))
            if SPAN_ERROR_RE.search(source) or any(
                isinstance(stmt, ast.Raise) for stmt in node.body
            ):
                return
            # Logging-only handlers still hide the failure from the span.
            calls = _calls_in(ast.Module(body=node.body, type_ignores=[]))
            if not calls <= {
                "debug", "info", "warning", "warn", "error", "exception", "critical",
                "print", "log", "logger", "logging",
            }:
                return
        self._add("TC010", node, "handler neither records nor re-raises")

    def _check_module_level(self) -> None:
        provider_nodes = [
            node
            for node in ast.walk(self.tree)
            if isinstance(node, ast.Call)
            and (dotted(node.func) or "").split(".")[-1] == "TracerProvider"
        ]
        if not provider_nodes:
            return
        if "set_global_textmap" in (self.attr_names | self.plain_names):
            return
        self._add("TC009", provider_nodes[0], "no set_global_textmap() in this file")

        # -- text-level rules --------------------------------------------------

    # -- small utilities ----------------------------------------------------

    def _parent_of(self, node: ast.AST) -> ast.AST | None:
        return getattr(node, "_tracelint_parent", None)

    def _name_used_with(self, name: str, func_name: str) -> bool:
        for sub in ast.walk(self.tree):
            if isinstance(sub, ast.Call) and (dotted(sub.func) or "").split(".")[-1] == func_name:
                if name in _names_in(sub):
                    return True
        return False

    def _looks_like_messaging(self, node: ast.Call) -> bool:
        if self.imports.mentions_messaging():
            return True
        receiver = ""
        if isinstance(node.func, ast.Attribute):
            receiver = dotted(node.func.value) or ast.unparse(node.func.value)
        return bool(
            re.search(r"producer|channel|topic|queue|broker|kafka|sqs|sns|bus|stream", receiver, re.I)
        )

    def _mentions_task_queue(self, node: ast.Call) -> bool:
        if any("celery" in m.lower() or "rq" == m.lower() for m in self.imports.modules):
            return True
        receiver = ""
        if isinstance(node.func, ast.Attribute):
            receiver = ast.unparse(node.func.value)
        return bool(re.search(r"task|job|celery|worker|queue", receiver, re.I))


def _annotate_parents(tree: ast.AST) -> None:
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            child._tracelint_parent = parent  # type: ignore[attr-defined]


def _legacy_header_findings(ctx: FileContext, comment_prefix: str = "#") -> list[Finding]:
    """Shared with the JS analyzer: TC008 is purely textual."""
    if TRACEPARENT_RE.search(ctx.source):
        return []
    findings: list[Finding] = []
    for index, line in enumerate(ctx.lines, start=1):
        stripped = line.strip()
        if stripped.startswith(comment_prefix):
            continue
        match = LEGACY_HEADER_RE.search(line)
        if match:
            findings.append(
                Finding(
                    rule_id="TC008",
                    path=ctx.path,
                    line=index,
                    column=match.start() + 1,
                    detail=match.group(1),
                    snippet=line,
                )
            )
    return findings


def analyze(ctx: FileContext) -> list[Finding]:
    """Analyze one Python file. Syntax errors yield no findings."""
    try:
        tree = ast.parse(ctx.source, filename=ctx.path)
    except SyntaxError:
        return []
    _annotate_parents(tree)
    findings = PythonAnalyzer(ctx, tree).run()
    findings.extend(_legacy_header_findings(ctx))
    return findings
