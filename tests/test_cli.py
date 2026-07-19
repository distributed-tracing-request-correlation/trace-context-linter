"""End-to-end CLI behaviour, including exit codes."""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from conftest import FIXTURES, REPO_ROOT
from tracelint.cli import EXIT_ERROR, EXIT_FINDINGS, EXIT_OK, main
from tracelint.rules.base import ALL_RULE_IDS

PY_DIR = str(FIXTURES / "python")
CLEAN_DIR = str(FIXTURES / "clean")


def invoke(capsys, *argv):
    code = main(["--no-config", "--no-color", *argv])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_findings_exit_one(capsys):
    code, out, _ = invoke(capsys, PY_DIR)
    assert code == EXIT_FINDINGS
    assert "TC004" in out


def test_clean_tree_exits_zero(capsys):
    code, out, _ = invoke(capsys, CLEAN_DIR)
    assert code == EXIT_OK
    assert "No trace-context issues found" in out


def test_exit_zero_flag(capsys):
    code, _, _ = invoke(capsys, "--exit-zero", PY_DIR)
    assert code == EXIT_OK


def test_missing_path_exits_two(capsys):
    code, _, err = invoke(capsys, "nowhere/at/all")
    assert code == EXIT_ERROR
    assert "does not exist" in err


def test_unknown_rule_id_is_a_usage_error():
    with pytest.raises(SystemExit) as excinfo:
        main(["--select", "TC999", PY_DIR])
    assert excinfo.value.code == EXIT_ERROR


def test_list_rules(capsys):
    code, out, _ = invoke(capsys, "--list-rules")
    assert code == EXIT_OK
    for rule_id in ALL_RULE_IDS:
        assert rule_id in out


def test_json_format(capsys):
    code, out, _ = invoke(capsys, "--format", "json", PY_DIR)
    assert code == EXIT_FINDINGS
    payload = json.loads(out)
    assert payload["summary"]["findings"] == len(payload["findings"])


def test_sarif_format(capsys):
    _, out, _ = invoke(capsys, "--format", "sarif", PY_DIR)
    assert json.loads(out)["version"] == "2.1.0"


def test_github_format(capsys):
    _, out, _ = invoke(capsys, "--format", "github", PY_DIR)
    assert out.startswith("::")


def test_select_and_ignore(capsys):
    _, out, _ = invoke(capsys, "--select", "TC001,TC004", PY_DIR)
    assert "TC001" in out and "TC004" in out and "TC002" not in out

    _, out, _ = invoke(capsys, "--ignore", "TC001", PY_DIR)
    assert "TC001 uninstrumented" not in out


def test_severity_flag(capsys):
    _, out, _ = invoke(capsys, "--severity", "error", PY_DIR)
    assert "[error]" in out and "[warning]" not in out


def test_exclude_flag(capsys):
    _, out, _ = invoke(capsys, "--exclude", "**/tc00[1-9]*.py", PY_DIR)
    assert "in 1 file(s)" in out


def test_output_file(capsys, tmp_path):
    target = tmp_path / "report.json"
    code, out, _ = invoke(capsys, "--format", "json", "--output", str(target), PY_DIR)
    assert code == EXIT_FINDINGS
    assert out == ""
    assert json.loads(target.read_text())["findings"]


def test_write_baseline_then_suppress(capsys, tmp_path):
    baseline = tmp_path / "baseline.json"
    code, _, err = invoke(capsys, "--write-baseline", str(baseline), PY_DIR)
    assert code == EXIT_OK
    assert "wrote" in err

    code, out, _ = invoke(capsys, "--baseline", str(baseline), PY_DIR)
    assert code == EXIT_OK
    assert "No trace-context issues found" in out
    assert "matched the baseline" in out


def test_explicit_config_file(capsys, tmp_path):
    config = tmp_path / ".tracelint.toml"
    config.write_text('[tracelint]\nselect = ["TC006"]\n')
    code = main(["--no-color", "--config", str(config), PY_DIR])
    out = capsys.readouterr().out
    assert code == EXIT_FINDINGS
    assert "TC006" in out and "TC001" not in out


def test_bad_config_exits_two(capsys, tmp_path):
    config = tmp_path / ".tracelint.toml"
    config.write_text("[tracelint\n")
    code = main(["--config", str(config), PY_DIR])
    assert code == EXIT_ERROR
    assert "invalid TOML" in capsys.readouterr().err


def test_module_entry_point_runs():
    result = subprocess.run(  # tracelint: ignore[TC007]
        [sys.executable, "-m", "tracelint", "--no-color", "--no-config", CLEAN_DIR],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == EXIT_OK
    assert "No trace-context issues found" in result.stdout


def test_shim_script_runs():
    result = subprocess.run(  # tracelint: ignore[TC007]
        [sys.executable, "tracelint.py", "--no-color", "--no-config", PY_DIR],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == EXIT_FINDINGS
    assert "TC002" in result.stdout


def test_version_flag():
    result = subprocess.run(  # tracelint: ignore[TC007]
        [sys.executable, "-m", "tracelint", "--version"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    assert result.stdout.startswith("tracelint ")
