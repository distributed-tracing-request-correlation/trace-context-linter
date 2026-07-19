"""Heuristic JS/TS analyzer behaviour."""

from __future__ import annotations

from pathlib import Path

import pytest

from conftest import FIXTURES, rule_ids_for
from tracelint.rules import js_rules
from tracelint.rules.base import FileContext

JS_FIXTURES = sorted((FIXTURES / "js").glob("tc*.js"))

# JS coverage is deliberately a subset: TC002/TC003/TC007 have Node analogues
# that are exercised inline below rather than with a whole fixture file.
JS_FIXTURE_RULES = {"TC001", "TC004", "TC005", "TC006", "TC008", "TC009", "TC010"}


def analyze_source(source: str, path: str = "sample.js"):
    return [f.rule_id for f in js_rules.analyze(FileContext(path=path, source=source))]


def test_js_fixture_set_matches_expectation():
    assert {path.name[:5].upper() for path in JS_FIXTURES} == JS_FIXTURE_RULES


@pytest.mark.parametrize("path", JS_FIXTURES, ids=lambda p: p.name)
def test_fixture_triggers_its_own_rule(path: Path):
    expected = path.name[:5].upper()
    assert expected in rule_ids_for(path)


@pytest.mark.parametrize("path", JS_FIXTURES, ids=lambda p: p.name)
def test_fixture_is_focused(path: Path):
    assert set(rule_ids_for(path)) == {path.name[:5].upper()}


def test_clean_js_fixture_reports_nothing():
    assert rule_ids_for(FIXTURES / "clean" / "instrumented.js") == []


def test_comments_are_masked():
    source = "// const r = await fetch('https://x');\nmodule.exports = {};\n"
    assert analyze_source(source) == []


def test_block_comments_are_masked_without_shifting_lines():
    source = "/*\n fetch('https://x')\n*/\nconst r = fetch('https://y');\n"
    masked = js_rules.mask_comments(source)
    assert masked.count("\n") == source.count("\n")
    findings = js_rules.analyze(FileContext(path="s.js", source=source))
    assert [(f.rule_id, f.line) for f in findings] == [("TC001", 4)]


def test_strings_containing_slashes_are_not_treated_as_comments():
    source = "const url = 'https://example.com/a//b';\nfetch(url);\n"
    assert analyze_source(source) == ["TC001"]


def test_worker_without_context_bind_is_tc002():
    source = "const { Worker } = require('worker_threads');\nconst w = new Worker('./job.js');\n"
    assert analyze_source(source) == ["TC002"]


def test_worker_with_context_bind_is_clean():
    source = (
        "const { Worker } = require('worker_threads');\n"
        "const { context } = require('@opentelemetry/api');\n"
        "const w = context.bind(context.active(), new Worker('./job.js'));\n"
    )
    assert analyze_source(source) == []


def test_detached_callback_near_a_span_is_tc003():
    source = (
        "const span = tracer.startActiveSpan('x', () => {});\n"
        "setImmediate(() => audit());\n"
    )
    assert "TC003" in analyze_source(source)


def test_child_process_without_inject_is_tc007():
    source = (
        "const child_process = require('child_process');\n"
        "child_process.spawn('./report.sh');\n"
    )
    assert analyze_source(source) == ["TC007"]


def test_typescript_extension_is_analyzed():
    findings = js_rules.analyze(
        FileContext(path="sample.ts", source="const r: Response = await fetch(url);\n")
    )
    assert [f.rule_id for f in findings] == ["TC001"]
