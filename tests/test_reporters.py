"""Output format contracts."""

from __future__ import annotations

import json

import pytest

from conftest import FIXTURES
from tracelint.config import Config
from tracelint.engine import Report, run
from tracelint.reporters import FORMATS, REPORTERS, github, sarif
from tracelint.reporters import json as json_reporter
from tracelint.reporters import text
from tracelint.rules.base import ALL_RULE_IDS, RULES


@pytest.fixture
def report() -> Report:
    return run([str(FIXTURES / "python")], Config())


@pytest.fixture
def empty_report() -> Report:
    return run([str(FIXTURES / "clean")], Config())


@pytest.mark.parametrize("name", FORMATS)
def test_every_format_renders_a_string(name, report, empty_report):
    for candidate in (report, empty_report):
        output = REPORTERS[name](candidate, False)
        assert isinstance(output, str)
        assert output.endswith("\n")


def test_text_groups_by_rule_and_links_docs(report):
    output = text.render(report, color=False)
    for rule_id in {f.rule_id for f in report.findings}:
        rule = RULES[rule_id]
        assert output.count(f"{rule.id} {rule.name}") == 1
        assert rule.url in output
    assert "finding(s) in 10 file(s)" in output


def test_text_reports_clean_runs(empty_report):
    assert "No trace-context issues found" in text.render(empty_report, color=False)


def test_color_is_opt_in(report):
    assert "\033[" not in text.render(report, color=False)
    assert "\033[" in text.render(report, color=True)


def test_no_color_env(monkeypatch):
    monkeypatch.setenv("NO_COLOR", "1")
    assert text.supports_color() is False


def test_json_shape(report):
    payload = json.loads(json_reporter.render(report))
    assert payload["version"] == 1
    assert payload["summary"]["files_scanned"] == 10
    assert payload["summary"]["findings"] == len(report.findings)
    entry = payload["findings"][0]
    assert set(entry) == {
        "rule",
        "name",
        "severity",
        "path",
        "line",
        "column",
        "message",
        "snippet",
        "url",
    }
    assert entry["url"].startswith("https://www.distributed-tracing.com/")


def test_sarif_shape(report):
    payload = json.loads(sarif.render(report))
    assert payload["version"] == "2.1.0"
    run_block = payload["runs"][0]
    driver = run_block["tool"]["driver"]
    assert driver["name"] == "tracelint"
    assert [rule["id"] for rule in driver["rules"]] == list(ALL_RULE_IDS)
    assert all(rule["helpUri"] for rule in driver["rules"])
    assert len(run_block["results"]) == len(report.findings)
    result = run_block["results"][0]
    assert result["level"] in {"note", "warning", "error"}
    assert driver["rules"][result["ruleIndex"]]["id"] == result["ruleId"]
    region = result["locations"][0]["physicalLocation"]["region"]
    assert region["startLine"] >= 1 and region["startColumn"] >= 1
    assert result["partialFingerprints"]["tracelintFingerprint/v1"]


def test_sarif_levels_cover_every_severity():
    assert set(sarif.LEVELS) == {"info", "warning", "error"}
    assert set(sarif.LEVELS.values()) == {"note", "warning", "error"}


def test_github_annotations(report):
    output = github.render(report)
    lines = output.strip().split("\n")
    assert len(lines) == len(report.findings) + 1
    assert lines[0].startswith("::error ") or lines[0].startswith("::warning ")
    assert "file=" in lines[0] and "line=" in lines[0] and "title=" in lines[0]
    assert lines[-1].startswith("::notice::tracelint scanned")


def test_github_escapes_separators():
    from tracelint.reporters.github import _escape_property

    assert _escape_property("a:b,c") == "a%3Ab%2Cc"
