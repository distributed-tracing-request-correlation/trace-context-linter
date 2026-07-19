"""Shared test fixtures and helpers."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

FIXTURES = Path(__file__).resolve().parent / "fixtures"

from tracelint.config import Config  # noqa: E402
from tracelint.engine import analyze_file  # noqa: E402
from tracelint.rules.base import ALL_RULE_IDS  # noqa: E402


@pytest.fixture
def fixtures() -> Path:
    return FIXTURES


@pytest.fixture
def default_config() -> Config:
    return Config()


def rule_ids_for(path: Path, enabled=None) -> list[str]:
    """Analyze one file and return the rule ids it reports, in order."""
    findings, errors = analyze_file(path, set(enabled or ALL_RULE_IDS))
    assert not errors, errors
    return [f.rule_id for f in findings]
