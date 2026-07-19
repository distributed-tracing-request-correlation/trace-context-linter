"""Each Python fixture must trigger exactly the rule it is named after."""

from __future__ import annotations

from pathlib import Path

import pytest

from conftest import FIXTURES, rule_ids_for
from tracelint.rules.base import ALL_RULE_IDS, FileContext
from tracelint.rules import python_rules

PY_FIXTURES = sorted((FIXTURES / "python").glob("tc*.py"))
CLEAN_FIXTURES = sorted((FIXTURES / "clean").glob("*.py"))


def analyze_source(source: str, path: str = "sample.py"):
    return python_rules.analyze(FileContext(path=path, source=source))


def test_every_rule_has_a_fixture():
    covered = {path.name[:5].upper() for path in PY_FIXTURES}
    assert covered == set(ALL_RULE_IDS)


@pytest.mark.parametrize("path", PY_FIXTURES, ids=lambda p: p.name)
def test_fixture_triggers_its_own_rule(path: Path):
    expected = path.name[:5].upper()
    ids = rule_ids_for(path)
    assert expected in ids, f"{path.name} did not report {expected}: got {sorted(set(ids))}"


@pytest.mark.parametrize("path", PY_FIXTURES, ids=lambda p: p.name)
def test_fixture_is_focused(path: Path):
    """A fixture may only report its own rule, so cross-talk is visible."""
    expected = path.name[:5].upper()
    assert set(rule_ids_for(path)) == {expected}


@pytest.mark.parametrize("path", CLEAN_FIXTURES, ids=lambda p: p.name)
def test_clean_fixtures_report_nothing(path: Path):
    assert rule_ids_for(path) == []


def test_syntax_errors_are_ignored():
    assert rule_ids_for(FIXTURES / "syntax_error.py") == []


def test_import_aliases_are_resolved():
    ids = analyze_source(
        "import requests as rq\n\ndef f():\n    return rq.get('https://x')\n"
    )
    assert [f.rule_id for f in ids] == ["TC001"]


def test_from_import_is_resolved():
    ids = analyze_source(
        "from urllib.request import urlopen\n\ndef f():\n    return urlopen('https://x')\n"
    )
    assert [f.rule_id for f in ids] == ["TC001"]


def test_instrumentation_import_silences_tc001():
    source = (
        "import requests\n"
        "from opentelemetry.instrumentation.requests import RequestsInstrumentor\n"
        "\n"
        "def f():\n"
        "    return requests.get('https://x')\n"
    )
    assert analyze_source(source) == []


def test_copy_context_silences_tc002():
    source = (
        "import contextvars\n"
        "import threading\n"
        "\n"
        "def f(fn):\n"
        "    ctx = contextvars.copy_context()\n"
        "    threading.Thread(target=ctx.run, args=(fn,)).start()\n"
    )
    assert analyze_source(source) == []


def test_awaited_task_is_not_tc003():
    source = (
        "import asyncio\n"
        "\n"
        "async def f(coro):\n"
        "    task = asyncio.create_task(coro)\n"
        "    await task\n"
    )
    assert analyze_source(source) == []


def test_start_span_in_with_is_not_tc006():
    source = (
        "from opentelemetry import trace\n"
        "tracer = trace.get_tracer(__name__)\n"
        "\n"
        "def f():\n"
        "    with tracer.start_span('x') as span:\n"
        "        span.set_attribute('a', 1)\n"
    )
    assert analyze_source(source) == []


def test_start_span_passed_to_use_span_is_not_tc006():
    source = (
        "from opentelemetry import trace\n"
        "from opentelemetry.trace import use_span\n"
        "tracer = trace.get_tracer(__name__)\n"
        "\n"
        "def f():\n"
        "    span = tracer.start_span('x')\n"
        "    with use_span(span, end_on_exit=True):\n"
        "        pass\n"
    )
    assert analyze_source(source) == []


def test_reraising_handler_is_not_tc010():
    source = (
        "from opentelemetry import trace\n"
        "tracer = trace.get_tracer(__name__)\n"
        "\n"
        "def f():\n"
        "    with tracer.start_as_current_span('x'):\n"
        "        try:\n"
        "            pass\n"
        "        except ValueError:\n"
        "            raise\n"
    )
    assert analyze_source(source) == []


def test_swallowed_exception_outside_a_span_is_not_reported():
    source = "def f():\n    try:\n        pass\n    except ValueError:\n        pass\n"
    assert analyze_source(source) == []


def test_traceparent_in_file_silences_tc008():
    source = "HEADERS = {'X-Request-ID': '1', 'traceparent': '00-a-b-01'}\n"
    assert analyze_source(source) == []


def test_findings_carry_location_and_docs_link():
    findings = analyze_source("import requests\n\ndef f():\n    requests.get('https://x')\n")
    finding = findings[0]
    assert finding.line == 4
    assert finding.column == 5
    assert finding.rule.url.startswith("https://www.distributed-tracing.com/")
    assert finding.snippet.strip() == "requests.get('https://x')"
