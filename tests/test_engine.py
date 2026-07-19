"""File discovery, suppression, baseline and severity filtering."""

from __future__ import annotations

import dataclasses
import json

import pytest

from conftest import FIXTURES
from tracelint import engine
from tracelint.config import Config
from tracelint.rules.base import Finding


def run(paths, **overrides):
    config = dataclasses.replace(Config(), **overrides)
    return engine.run([str(p) for p in paths], config)


def test_discovery_walks_directories():
    report = run([FIXTURES / "python"])
    assert report.files_scanned == 10
    assert len(report.findings) >= 10


def test_discovery_rejects_missing_paths():
    with pytest.raises(engine.EngineError, match="does not exist"):
        run(["definitely/not/here"])


def test_exclude_globs_skip_files(tmp_path):
    (tmp_path / "vendor").mkdir()
    (tmp_path / "vendor" / "a.py").write_text("import requests\nrequests.get('u')\n")
    (tmp_path / "b.py").write_text("import requests\nrequests.get('u')\n")
    report = run([tmp_path], exclude=Config().exclude + ("**/vendor/**",))
    assert report.files_scanned == 1
    assert report.findings[0].path.endswith("b.py")


def test_node_modules_excluded_by_default(tmp_path):
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "a.js").write_text("fetch('https://x');\n")
    report = run([tmp_path])
    assert report.files_scanned == 0


def test_select_limits_rules():
    report = run([FIXTURES / "python"], select=("TC004",))
    assert {f.rule_id for f in report.findings} == {"TC004"}


def test_ignore_removes_rules():
    report = run([FIXTURES / "python"], ignore=("TC001", "TC002"))
    reported = {f.rule_id for f in report.findings}
    assert not reported & {"TC001", "TC002"}
    assert "TC004" in reported


def test_severity_filter():
    report = run([FIXTURES / "python"], severity="error")
    assert {f.severity for f in report.findings} == {"error"}


def test_inline_suppressions_are_counted_not_reported():
    report = run([FIXTURES / "suppressions.py"])
    assert report.findings == []
    assert report.suppressed == 2


def test_file_level_suppression_is_scoped_to_listed_rules():
    report = run([FIXTURES / "file_suppressed.py"])
    assert [f.rule_id for f in report.findings] == ["TC002"]
    assert report.suppressed == 1


def test_parse_suppressions_variants():
    per_line, file_level = engine.parse_suppressions(
        [
            "# tracelint: ignore-file[TC001]",
            "x = 1  # tracelint: ignore",
            "y = 2  # tracelint: ignore[TC002, TC003]",
            "z = 3",
        ]
    )
    assert file_level == {"TC001"}
    assert per_line[2] is None
    assert per_line[3] == {"TC002", "TC003"}
    assert 4 not in per_line


def test_baseline_round_trip(tmp_path):
    baseline = tmp_path / "baseline.json"
    first = run([FIXTURES / "python"])
    engine.write_baseline(str(baseline), first.findings)

    payload = json.loads(baseline.read_text())
    assert payload["version"] == 1
    assert len(payload["fingerprints"]) == len(first.findings)

    second = run([FIXTURES / "python"], baseline=str(baseline))
    assert second.findings == []
    assert second.baselined == len(first.findings)


def test_baseline_still_reports_new_findings(tmp_path):
    baseline = tmp_path / "baseline.json"
    baseline.write_text(json.dumps({"version": 1, "fingerprints": []}))
    report = run([FIXTURES / "python" / "tc004_producer.py"], baseline=str(baseline))
    assert report.findings


def test_missing_baseline_is_an_error(tmp_path):
    with pytest.raises(engine.EngineError, match="baseline file not found"):
        run([FIXTURES / "python"], baseline=str(tmp_path / "nope.json"))


def test_fingerprint_is_line_number_independent():
    a = Finding("TC001", "a.py", 10, snippet="requests.get(url)")
    b = Finding("TC001", "a.py", 99, snippet="  requests.get(url)  ")
    assert a.fingerprint() == b.fingerprint()


def test_unreadable_file_is_reported_as_an_error(tmp_path):
    bad = tmp_path / "bad.py"
    bad.write_bytes(b"\xff\xfe\x00import requests\n")
    report = run([tmp_path])
    assert report.errors and "cannot read" in report.errors[0]


def test_worst_severity():
    report = run([FIXTURES / "python"])
    assert report.worst_severity() == "error"
    assert run([FIXTURES / "clean"]).worst_severity() is None
