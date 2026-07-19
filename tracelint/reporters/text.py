"""Human-readable terminal reporter with optional ANSI colour.

Findings are grouped by rule so that the documentation link for a rule is
printed once per group rather than once per finding.
"""

from __future__ import annotations

import os
import sys
from collections import defaultdict

from ..engine import Report
from ..rules.base import RULES

RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
COLORS = {
    "error": "\033[31m",
    "warning": "\033[33m",
    "info": "\033[36m",
}


def supports_color(stream=None) -> bool:
    stream = stream or sys.stdout
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    return bool(getattr(stream, "isatty", lambda: False)())


class _Paint:
    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def __call__(self, text: str, code: str) -> str:
        return f"{code}{text}{RESET}" if self.enabled else text


def render(report: Report, color: bool = True) -> str:
    paint = _Paint(color)
    out: list[str] = []

    for error in report.errors:
        out.append(paint(f"error: {error}", COLORS["error"]))
    if report.errors:
        out.append("")

    if not report.findings:
        out.append(
            paint("No trace-context issues found", COLORS["info"])
            + f" in {report.files_scanned} file(s)."
        )
        out.append(_footer(report, paint))
        return "\n".join(out).rstrip() + "\n"

    grouped: dict[str, list] = defaultdict(list)
    for finding in report.findings:
        grouped[finding.rule_id].append(finding)

    for rule_id in sorted(grouped):
        rule = RULES[rule_id]
        color_code = COLORS[rule.severity]
        header = paint(f"{rule.id} {rule.name}", BOLD + color_code)
        out.append(f"{header} {paint('[' + rule.severity + ']', color_code)}")
        out.append(f"  {rule.message}")
        for finding in grouped[rule_id]:
            location = paint(f"{finding.path}:{finding.line}:{finding.column}", BOLD)
            detail = f" — {finding.detail}" if finding.detail else ""
            out.append(f"    {location}{detail}")
            snippet = finding.snippet.strip()
            if snippet:
                out.append(f"      {paint(snippet, DIM)}")
        out.append(f"  {paint('learn more: ' + rule.url, DIM)}")
        out.append("")

    out.append(_summary(report, paint))
    out.append(_footer(report, paint))
    return "\n".join(out).rstrip() + "\n"


def _summary(report: Report, paint: _Paint) -> str:
    counts = report.counts_by_severity()
    parts = [
        paint(f"{counts[name]} {name}", COLORS[name])
        for name in ("error", "warning", "info")
        if counts[name]
    ]
    total = len(report.findings)
    joined = ", ".join(parts) if parts else "0"
    return f"{total} finding(s) in {report.files_scanned} file(s): {joined}"


def _footer(report: Report, paint: _Paint) -> str:
    extras = []
    if report.suppressed:
        extras.append(f"{report.suppressed} suppressed by inline comments")
    if report.baselined:
        extras.append(f"{report.baselined} matched the baseline")
    if not extras:
        return ""
    return paint("(" + "; ".join(extras) + ")", DIM)
