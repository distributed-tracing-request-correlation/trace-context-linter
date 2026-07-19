# trace-context-linter

A static analyzer that finds the places in your codebase where distributed-trace
context is likely to be dropped: thread pools that lose the active span, message
producers that never inject `traceparent`, spans that are started and never
ended, exceptions swallowed inside a span.

These are not crashes. They are the reason a trace that should span six services
shows up in your backend as four unrelated traces, and why the one request you
need to debug is the one you cannot follow. They also do not show up in normal
tests, because everything still works — the telemetry is just wrong.

`tracelint` reads your source and points at the specific line, with a link to an
explanation of why that particular boundary loses context. Background on the
underlying mechanics is at
[distributed-tracing.com](https://www.distributed-tracing.com/).

- **Python** is analyzed with the standard library `ast` module. Structure is
  exact: which call sits inside which `with` block, whether a name is ever
  awaited, what an import alias actually refers to.
- **JavaScript and TypeScript** are analyzed with regular expressions over a
  comment-masked copy of the source. This is a genuine heuristic — there is no
  JS parser in the Python standard library. It finds the common shapes and will
  miss anything hidden behind indirection. Treat JS findings as "look here".

Ten rules, four output formats (text, JSON, SARIF, GitHub annotations), a
GitHub Action, and no third-party dependencies.

---

## Contents

- [Requirements](#requirements)
- [Getting it](#getting-it)
- [Quick start](#quick-start)
- [The rules](#the-rules)
- [Command-line options](#command-line-options)
- [Output formats](#output-formats)
- [Configuration file](#configuration-file)
- [Suppressing findings](#suppressing-findings)
- [Baselines](#baselines)
- [Using it in CI](#using-it-in-ci)
- [How it works](#how-it-works)
- [Limitations](#limitations)
- [Development](#development)
- [Further reading](#further-reading)
- [License](#license)

---

## Requirements

- Python 3.11 or newer. (On 3.10 everything works except TOML config files,
  which need either 3.11's `tomllib` or the `tomli` package installed.)
- Nothing else. The linter uses only the standard library.

Development additionally needs `pytest`, listed in `requirements-dev.txt`.

## Getting it

This tool is not published to PyPI. Clone the repository and run it from source:

```bash
git clone https://github.com/distributed-tracing-request-correlation/trace-context-linter.git
cd trace-context-linter
python -m tracelint --help
```

There is nothing to build and nothing to install. To lint a project elsewhere on
disk, either pass an absolute path:

```bash
python -m tracelint /path/to/your/service
```

…or put the clone on `PYTHONPATH` and run it from your project:

```bash
cd /path/to/your/service
PYTHONPATH=/path/to/trace-context-linter python -m tracelint src
```

A shim script is also provided so the linter can be invoked as a plain
executable, which is convenient for pre-commit hooks and Makefiles:

```bash
/path/to/trace-context-linter/tracelint.py src
```

## Quick start

The repository ships a deliberately broken example service. Scan it:

```console
$ python -m tracelint --no-config examples/checkout_service
TC001 uninstrumented-http-client [warning]
  Outbound HTTP call in a file with no OpenTelemetry instrumentation import; the request will not carry a traceparent header
    examples/checkout_service/app.py:29:12 — requests.post()
      return requests.post("https://inventory.internal/reserve", json=order, timeout=5)
  learn more: https://www.distributed-tracing.com/sdk-implementation-context-propagation/opentelemetry-sdk-setup-for-backend-services/

TC002 thread-pool-context-loss [error]
  Work handed to a thread or process pool without copying the active context; spans created in the worker will be orphaned
    examples/checkout_service/app.py:48:9 — executor.submit()
      pool.submit(charge_card, order)
    examples/checkout_service/app.py:49:9 — threading.Thread(target=...)
      threading.Thread(target=notify, args=(order,)).start()
  learn more: https://www.distributed-tracing.com/sdk-implementation-context-propagation/trace-context-in-multi-threaded-environments/

TC004 producer-without-inject [error]
  Message published without injecting trace context into headers or message attributes; the consumer cannot continue the trace
    examples/checkout_service/app.py:39:5 — send()
      producer.send("order-events", value=order)
  learn more: https://www.distributed-tracing.com/baggage-metadata-routing-workflows/propagating-baggage-across-kafka-and-grpc/injecting-baggage-into-kafka-message-headers/

  … TC006, TC007, TC008, TC009 and TC010 follow …

10 finding(s) in 2 file(s): 3 error, 5 warning, 2 info
```

`examples/checkout_service_fixed/` is the same service with every boundary
repaired, and is the reference for what "clean" looks like:

```console
$ python -m tracelint --no-config examples/checkout_service_fixed
No trace-context issues found in 2 file(s).
```

Findings are grouped by rule, so the documentation link appears once per rule
rather than once per finding. Exit status is `1` when anything was reported,
`0` when nothing was, and `2` for a usage or configuration error.

## The rules

`docs/rules.md` has a full page per rule: what it matches, why the trace breaks,
a corrected code sample, and further reading. Summary:

| Rule    | Severity  | What it flags                                                                 |
| ------- | --------- | ----------------------------------------------------------------------------- |
| `TC001` | `warning` | Raw HTTP client call in a file with no OTel instrumentation import             |
| `TC002` | `error`   | `Thread`/`submit`/`map`/`Worker` without `copy_context()` or a context attach  |
| `TC003` | `warning` | `create_task` / `ensure_future` / `run_in_executor` never awaited              |
| `TC004` | `error`   | Kafka, RabbitMQ or SQS publish with no `inject()` nearby                       |
| `TC005` | `error`   | Consume loop or callback with no `extract()` in the file                       |
| `TC006` | `warning` | `start_span()` outside a context manager — never current, possibly never ended |
| `TC007` | `warning` | `subprocess`, Celery `.delay()` / `.apply_async()` with no carrier             |
| `TC008` | `info`    | `X-Request-ID` / `X-Correlation-ID` / `X-B3-*` where `traceparent` is absent   |
| `TC009` | `warning` | `TracerProvider` configured without `set_global_textmap()`                     |
| `TC010` | `warning` | Exception swallowed inside a span with no `record_exception` / `set_status`    |

Severity is a statement of confidence as much as impact: `error` means context is
almost certainly lost and the fix is well understood, `warning` means it probably
is, `info` means it is worth a look. Print the table with the messages and links
attached using `--list-rules`:

```console
$ python -m tracelint --list-rules
Rule   Severity  Name
------------------------------------------------------------
TC001  warning   uninstrumented-http-client
       Outbound HTTP call in a file with no OpenTelemetry instrumentation import; the request will not carry a traceparent header
       https://www.distributed-tracing.com/sdk-implementation-context-propagation/opentelemetry-sdk-setup-for-backend-services/

TC002  error     thread-pool-context-loss
       Work handed to a thread or process pool without copying the active context; spans created in the worker will be orphaned
       https://www.distributed-tracing.com/sdk-implementation-context-propagation/trace-context-in-multi-threaded-environments/
…
```

## Command-line options

```
python -m tracelint [options] [paths ...]
```

`paths` may be files or directories, and defaults to the current directory.
Directories are walked recursively; `.py`, `.pyi`, `.js`, `.jsx`, `.mjs`, `.cjs`,
`.ts`, `.tsx`, `.mts` and `.cts` files are analyzed, everything else is skipped.

| Option                    | Description                                                                                          |
| ------------------------- | ---------------------------------------------------------------------------------------------------- |
| `--format {text,json,sarif,github}` | Output format. Default `text`.                                                              |
| `--severity {info,warning,error}`   | Minimum severity to report. Default `info`.                                                 |
| `--select IDS`            | Comma-separated rule ids to run, e.g. `--select TC002,TC004`. Everything else is skipped.              |
| `--ignore IDS`            | Comma-separated rule ids to skip. Applied after `--select`.                                            |
| `--exclude GLOB`          | Skip paths matching a glob. Repeatable; added to the built-in excludes.                                |
| `--config PATH`           | Use this config file instead of searching for one.                                                     |
| `--no-config`             | Ignore any config file that would otherwise be discovered.                                             |
| `--baseline PATH`         | Suppress every finding recorded in this baseline file.                                                 |
| `--write-baseline PATH`   | Write the current findings to a baseline file and exit `0`.                                            |
| `--exit-zero`             | Report findings but always exit `0`.                                                                   |
| `--no-color`              | Disable ANSI colour in text output.                                                                    |
| `--output PATH`           | Write the report to a file instead of stdout.                                                          |
| `--list-rules`            | Print the rule table and exit.                                                                         |
| `--version`               | Print the version and exit.                                                                            |
| `-h`, `--help`            | Show usage.                                                                                            |

Built-in excludes, always applied: `.git`, `.hg`, `node_modules`, `.venv`,
`venv`, `__pycache__`, `dist`, `build`, `site-packages` and `*.min.js`.

Colour is enabled for `text` output when stdout is a TTY and `--output` was not
used. `NO_COLOR` in the environment disables it; `FORCE_COLOR` enables it for a
non-TTY stream. `NO_COLOR` takes precedence if both are set.

**Exit codes**

| Code | Meaning                                                        |
| ---- | -------------------------------------------------------------- |
| `0`  | No findings at or above the configured severity, or `--exit-zero` |
| `1`  | Findings were reported                                          |
| `2`  | Usage error, bad config, or a path that does not exist          |

### Examples

```bash
# Only the two rules that matter most for a queue-heavy service
python -m tracelint --select TC004,TC005 services/

# Errors only, as GitHub annotations, in CI
python -m tracelint --format github --severity error src

# SARIF for code scanning, written to a file
python -m tracelint --format sarif --output tracelint.sarif src

# Adopt the tool on a legacy codebase without a red build
python -m tracelint --write-baseline .tracelint-baseline.json src
python -m tracelint --baseline .tracelint-baseline.json src

# Skip generated code and vendored trees
python -m tracelint --exclude '**/generated/**' --exclude '**/vendor/**' .
```

## Output formats

### `text`

The default. Grouped by rule, colourised when attached to a terminal, with the
documentation link printed once per group. Shown under [Quick start](#quick-start).

### `json`

Stable, versioned, easy to post-process:

```console
$ python -m tracelint --no-config --format json examples/checkout_service
{
  "version": 1,
  "summary": {
    "files_scanned": 2,
    "findings": 10,
    "suppressed": 0,
    "baselined": 0,
    "by_severity": {
      "error": 3,
      "warning": 5,
      "info": 2
    }
  },
  "findings": [
    {
      "rule": "TC009",
      "name": "provider-without-propagator",
      "severity": "warning",
      "path": "examples/checkout_service/app.py",
      "line": 23,
      "column": 16,
      "message": "TracerProvider configured without set_global_textmap(); the global propagator may not match the format your peers speak (no set_global_textmap() in this file)",
      "snippet": "provider = TracerProvider()",
      "url": "https://www.distributed-tracing.com/distributed-tracing-fundamentals-architecture/understanding-w3c-tracecontext-propagation/"
    }
  ],
  "errors": []
}
```

Count the errors in a shell:

```bash
python -m tracelint --format json --exit-zero src \
  | python -c 'import json,sys; print(json.load(sys.stdin)["summary"]["by_severity"]["error"])'
```

### `sarif`

SARIF 2.1.0, which GitHub code scanning accepts directly. All ten rules are
declared in the run's `tool.driver.rules`, each with its `helpUri`, so findings
render with a "learn more" link in the GitHub UI. Results carry
`partialFingerprints`, so GitHub can track a finding across commits even when
line numbers move.

```console
$ python -m tracelint --no-config --format sarif examples/checkout_service | head -20
{
  "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
  "version": "2.1.0",
  "runs": [
    {
      "tool": {
        "driver": {
          "name": "tracelint",
          "informationUri": "https://www.distributed-tracing.com/",
          "version": "0.1.0",
          "rules": [
            {
              "id": "TC001",
              "name": "UninstrumentedHttpClient",
              "shortDescription": {
                "text": "uninstrumented-http-client"
              },
              …
```

Severity maps to SARIF levels as `info` → `note`, `warning` → `warning`,
`error` → `error`.

### `github`

GitHub Actions workflow commands, which appear as inline annotations on the pull
request diff:

```console
$ python -m tracelint --no-config --format github examples/checkout_service
::error file=examples/checkout_service/app.py,line=39,col=5,title=TC004 producer-without-inject::Message published without injecting trace context into headers or message attributes; the consumer cannot continue the trace (send()). See https://www.distributed-tracing.com/baggage-metadata-routing-workflows/propagating-baggage-across-kafka-and-grpc/injecting-baggage-into-kafka-message-headers/
::notice::tracelint scanned 2 file(s): 3 error, 5 warning, 2 info
```

## Configuration file

Settings can live in `.tracelint.toml` (a `[tracelint]` table) or in
`pyproject.toml` (a `[tool.tracelint]` table). The linter searches upwards from
the first path argument until it finds one.

```toml
[tracelint]
# Minimum severity to report: info | warning | error
severity = "warning"

# Output format: text | json | sarif | github
format = "text"

# Rules to run. Omit to run all of them.
select = ["TC001", "TC002", "TC003", "TC004", "TC005", "TC006", "TC007", "TC009", "TC010"]

# Rules to skip. Applied after `select`.
ignore = ["TC008"]

# Extra globs to skip, added to the built-in excludes.
exclude = ["tests/fixtures/**", "**/generated/**"]

# Suppress everything recorded here.
baseline = ".tracelint-baseline.json"

# Report findings but always exit 0.
exit_zero = false

# Colourise text output when stdout is a terminal.
color = true
```

The same keys work under `[tool.tracelint]` in `pyproject.toml`. If both files
exist in the same directory, `.tracelint.toml` wins.

Precedence, lowest to highest: built-in defaults, `pyproject.toml`,
`.tracelint.toml`, `--config`, command-line flags. `exclude` is additive — the
built-in excludes are never removed. Unknown keys, unknown rule ids and invalid
severities are rejected with an error rather than ignored.

This repository's own `.tracelint.toml` is a working, commented example.

## Suppressing findings

Add a comment on the offending line:

```python
requests.get(url, timeout=5)  # tracelint: ignore[TC001]
```

Several rules at once:

```python
pool.submit(handle, item)  # tracelint: ignore[TC002, TC003]
```

Everything on that line:

```python
threading.Thread(target=fn).start()  # tracelint: ignore
```

An entire file, from anywhere in it:

```python
# tracelint: ignore-file[TC001]
```

Or, with no rule list, the whole file:

```python
# tracelint: ignore-file
```

`//` comments work identically in JavaScript and TypeScript. For findings that
span several lines, the comment may sit on any line of the statement.

Suppressed findings are counted and reported in the footer, so they stay visible:

```
1 finding(s) in 3 file(s): 1 error
(3 suppressed by inline comments)
```

## Baselines

On an existing codebase the first run is usually long. A baseline records the
current findings so CI can enforce "no new problems" while you work through the
backlog:

```bash
python -m tracelint --write-baseline .tracelint-baseline.json src
python -m tracelint --baseline .tracelint-baseline.json src   # exits 0
```

The baseline is JSON, human-readable, and meant to be committed:

```json
{
  "version": 1,
  "fingerprints": [
    "TC002|src/worker.py|threading.Thread(target=notify, args=(order,)).start()"
  ]
}
```

A fingerprint is `rule id | file path | the source line, stripped`. It contains
no line number, so unrelated edits above a finding do not invalidate the entry —
but changing the line itself, or moving it to another file, does, and the finding
reappears. Baselined findings are counted in the footer.

## Using it in CI

### As a GitHub Action

The repository is itself a composite action. Reference it directly:

```yaml
# .github/workflows/tracelint.yml
name: tracelint

on: [pull_request]

permissions:
  contents: read
  security-events: write   # required for the SARIF upload

jobs:
  trace-context:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - uses: distributed-tracing-request-correlation/trace-context-linter@main
        with:
          paths: src
          severity: warning
```

Findings appear as inline annotations on the diff, and also in the repository's
Security → Code scanning tab via the SARIF upload.

Action inputs:

| Input              | Default          | Description                                                     |
| ------------------ | ---------------- | --------------------------------------------------------------- |
| `paths`            | `.`              | Space-separated files or directories to scan.                    |
| `format`           | `github`         | Format written to the job log.                                   |
| `severity`         | `info`           | Minimum severity to report.                                      |
| `select`           | *(all)*          | Comma-separated rule ids to enable.                              |
| `ignore`           | *(none)*         | Comma-separated rule ids to disable.                             |
| `config`           | *(discovered)*   | Explicit config file path.                                       |
| `baseline`         | *(none)*         | Baseline file whose findings are suppressed.                     |
| `upload-sarif`     | `true`           | Also write SARIF and upload it to code scanning.                 |
| `sarif-file`       | `tracelint.sarif`| Where the SARIF report is written.                               |
| `fail-on-findings` | `true`           | Fail the step when findings are reported.                        |
| `python-version`   | `3.12`           | Python used to run the linter.                                   |

Action outputs: `findings` (the count) and `sarif-file` (the report path).

To report without blocking merges while you adopt the tool:

```yaml
      - uses: distributed-tracing-request-correlation/trace-context-linter@main
        with:
          paths: src
          fail-on-findings: 'false'
```

### Without the action

Any CI system can clone and run it:

```yaml
      - name: Trace-context lint
        run: |
          git clone --depth 1 https://github.com/distributed-tracing-request-correlation/trace-context-linter.git /tmp/tracelint
          PYTHONPATH=/tmp/tracelint python -m tracelint --format github --severity warning src
```

### As a pre-commit hook

```bash
#!/bin/sh
# .git/hooks/pre-commit
exec /path/to/trace-context-linter/tracelint.py --severity error .
```

## How it works

```
tracelint/
├── cli.py                  argument parsing, exit codes
├── config.py               TOML discovery, parsing, precedence
├── engine.py               file walking, dispatch, suppression, baselines
├── rules/
│   ├── base.py             rule table, Finding, severities
│   ├── python_rules.py     ast-based analyzer
│   └── js_rules.py         regex analyzer + comment masker
└── reporters/
    ├── text.py             grouped, colourised terminal output
    ├── json.py             versioned JSON
    ├── sarif.py            SARIF 2.1.0
    └── github.py           workflow-command annotations
```

Every rule — id, severity, message, documentation link — is declared exactly once,
in `rules/base.py`. Analyzers reference rules by id and never carry their own copy
of the text, so the terminal output, the JSON, the SARIF rule descriptors and
`--list-rules` can never disagree.

**Python.** The file is parsed with `ast.parse`. Two passes follow. The first
collects an import table (so `import requests as rq` and
`from urllib.request import urlopen` both resolve to their canonical dotted names)
plus a flat inventory of every call, attribute and awaited name in the module —
this is what answers file-level questions such as "does anything here call
`extract()`?". The second pass walks the tree with a parent pointer on every node
and a stack of enclosing functions and span-carrying `with` blocks, which is how
TC003 knows whether a task's result is discarded, TC006 knows whether a
`start_span` call is a `withitem`, and TC010 knows whether an `except` handler is
lexically inside a span. Files with syntax errors are skipped silently.

**JavaScript and TypeScript.** The source is first run through a small state
machine that blanks out the bodies of `//` and `/* */` comments while preserving
every line break and column offset, so a commented-out `fetch()` is not reported
and the positions in the output still match the original file. String literals
are left intact, so `'https://example.com/a//b'` is not mistaken for a comment.
The masked text is then matched line by line, with a few whole-file checks for
rules that depend on something appearing anywhere in the file.

**After analysis.** Each file's findings are filtered against the enabled rule
set, then inline `tracelint: ignore` comments, then the baseline, then the
severity floor. What survives is sorted by path, line, column and rule id, so
output is deterministic and diffable.

## Limitations

Worth knowing before you wire it into a blocking CI gate.

- **It is a linter, not a proof.** It reasons about one file at a time. A helper
  in `context.py` that correctly copies context will not be recognised at the
  call site in `worker.py`, so wrappers and internal frameworks produce false
  positives. `--ignore`, `--exclude` and inline suppressions exist for this.
- **Absence-based rules are file-scoped.** TC001, TC005, TC008 and TC009 ask
  whether something appears anywhere in the same file. Instrumentation registered
  once in a `bootstrap.py` will not silence TC001 elsewhere.
- **JS/TS analysis is regex-based.** No JS parser ships with Python. Unusual
  formatting, heavy indirection, or a producer called through a variable will be
  missed. Python analysis is exact about structure; JS analysis is not.
- **TC002 cannot see into `ProcessPoolExecutor`.** It flags the boundary, but
  `copy_context()` is not the fix there — context must be serialised into the
  arguments. See `docs/rules.md`.
- **Other languages are not analyzed.** Go, Java, Rust and C# files are skipped
  entirely rather than analyzed badly.
- **No autofix.** Every rule page in `docs/rules.md` carries a corrected sample,
  but nothing is rewritten for you.

## Development

```bash
git clone https://github.com/distributed-tracing-request-correlation/trace-context-linter.git
cd trace-context-linter
python -m pip install -r requirements-dev.txt
python -m pytest
```

The suite covers each analyzer, the engine, config loading, all four reporters
and the CLI end to end.

Fixtures live under `tests/fixtures/`:

- `tests/fixtures/python/tcNNN_*.py` — one file per rule. A test asserts that
  each fixture reports its own rule **and nothing else**, so a rule that starts
  firing too broadly fails the build.
- `tests/fixtures/js/tcNNN_*.js` — the same idea for the JS analyzer.
- `tests/fixtures/clean/` — correctly instrumented equivalents that must produce
  zero findings.

Adding a rule means: a `Rule(...)` entry in `rules/base.py` (with a real
documentation link), the detection itself in `python_rules.py` and/or
`js_rules.py`, a fixture that triggers it, a clean fixture that does not, and a
section in `docs/rules.md`. The test that compares fixture names against the rule
table will fail until the fixture exists.

## Further reading

The rules encode a handful of ideas about how context moves between processes.
For the reasoning behind them:

- [Understanding W3C TraceContext propagation](https://www.distributed-tracing.com/distributed-tracing-fundamentals-architecture/understanding-w3c-tracecontext-propagation/) — what `traceparent` actually contains and why the format matters.
- [Trace context in multi-threaded environments](https://www.distributed-tracing.com/sdk-implementation-context-propagation/trace-context-in-multi-threaded-environments/) — the background for TC002.
- [Handling async boundaries in Node.js and Python](https://www.distributed-tracing.com/sdk-implementation-context-propagation/handling-async-boundaries-in-nodejs-and-python/) — the background for TC003.
- [Propagating trace context through Kafka consumers](https://www.distributed-tracing.com/sdk-implementation-context-propagation/context-propagation-across-service-meshes/propagating-trace-context-through-kafka-consumers/) — the background for TC004 and TC005.
- [Span lifecycle and parent/child relationships](https://www.distributed-tracing.com/distributed-tracing-fundamentals-architecture/span-lifecycle-and-parent-child-relationships/) — why an unended span disappears.

Per-rule links are printed with every finding and collected in `docs/rules.md`.

## License

MIT — see [LICENSE](LICENSE).
