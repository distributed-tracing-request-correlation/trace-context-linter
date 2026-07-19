"""GitHub Actions workflow-command reporter.

Emits ``::error file=...,line=...::message`` lines, which GitHub renders as
inline annotations on the pull request diff.
"""

from __future__ import annotations

from ..engine import Report

LEVELS = {"error": "error", "warning": "warning", "info": "notice"}


def _escape(text: str) -> str:
    return text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")


def _escape_property(text: str) -> str:
    return _escape(text).replace(":", "%3A").replace(",", "%2C")


def render(report: Report, color: bool = False) -> str:
    lines: list[str] = []
    for finding in report.findings:
        level = LEVELS[finding.severity]
        title = _escape_property(f"{finding.rule_id} {finding.rule.name}")
        message = _escape(f"{finding.message}. See {finding.rule.url}")
        lines.append(
            f"::{level} file={_escape_property(finding.path)},"
            f"line={finding.line},col={finding.column},title={title}::{message}"
        )
    counts = report.counts_by_severity()
    lines.append(
        f"::notice::tracelint scanned {report.files_scanned} file(s): "
        f"{counts['error']} error, {counts['warning']} warning, {counts['info']} info"
    )
    return "\n".join(lines) + "\n"
