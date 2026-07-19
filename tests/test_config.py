"""Config file discovery, parsing and validation."""

from __future__ import annotations

import pytest

from tracelint import config as config_module
from tracelint.config import Config, ConfigError


def test_defaults():
    config = Config()
    assert config.severity == "info"
    assert config.format == "text"
    assert "**/node_modules/**" in config.exclude
    assert config.enabled_rules() == set(config.select)


def test_tracelint_toml_is_read(tmp_path):
    (tmp_path / ".tracelint.toml").write_text(
        '[tracelint]\nseverity = "warning"\nignore = ["TC008"]\nexclude = ["tests/**"]\n'
    )
    config = config_module.load(start=tmp_path)
    assert config.severity == "warning"
    assert config.ignore == ("TC008",)
    assert "tests/**" in config.exclude
    assert "**/node_modules/**" in config.exclude


def test_pyproject_tool_table_is_read(tmp_path):
    (tmp_path / "pyproject.toml").write_text(
        '[tool.tracelint]\nformat = "json"\nselect = ["TC001", "TC002"]\n'
    )
    config = config_module.load(start=tmp_path)
    assert config.format == "json"
    assert config.select == ("TC001", "TC002")


def test_tracelint_toml_wins_over_pyproject(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[tool.tracelint]\nformat = "json"\n')
    (tmp_path / ".tracelint.toml").write_text('[tracelint]\nformat = "sarif"\n')
    assert config_module.load(start=tmp_path).format == "sarif"


def test_config_is_discovered_in_a_parent_directory(tmp_path):
    (tmp_path / ".tracelint.toml").write_text('[tracelint]\nseverity = "error"\n')
    nested = tmp_path / "a" / "b"
    nested.mkdir(parents=True)
    assert config_module.load(start=nested).severity == "error"


def test_pyproject_without_tool_table_is_ignored(tmp_path):
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "demo"\n')
    assert config_module.load(start=tmp_path).severity == "info"


def test_explicit_config_must_exist():
    with pytest.raises(ConfigError, match="not found"):
        config_module.load("missing.toml")


def test_unknown_option_is_rejected(tmp_path):
    path = tmp_path / ".tracelint.toml"
    path.write_text("[tracelint]\nsevrity = \"error\"\n")
    with pytest.raises(ConfigError, match="unknown option"):
        config_module.load(str(path))


def test_unknown_rule_id_is_rejected(tmp_path):
    path = tmp_path / ".tracelint.toml"
    path.write_text('[tracelint]\nignore = ["TC999"]\n')
    with pytest.raises(ConfigError, match="unknown rule id"):
        config_module.load(str(path))


def test_bad_severity_is_rejected(tmp_path):
    path = tmp_path / ".tracelint.toml"
    path.write_text('[tracelint]\nseverity = "loud"\n')
    with pytest.raises(ConfigError, match="severity must be one of"):
        config_module.load(str(path))


def test_invalid_toml_is_rejected(tmp_path):
    path = tmp_path / ".tracelint.toml"
    path.write_text("[tracelint\n")
    with pytest.raises(ConfigError, match="invalid TOML"):
        config_module.load(str(path))


def test_shipped_config_example_parses():
    from pathlib import Path

    example = Path(__file__).resolve().parent.parent / ".tracelint.toml"
    assert example.is_file()
    config = config_module.load(str(example))
    assert config.enabled_rules()
