"""Machine-readable JSON reporter."""

from __future__ import annotations

import json as _json

from ..engine import Report

SCHEMA_VERSION = 1


def render(report: Report, color: bool = False) -> str:
    payload = {
        "version": SCHEMA_VERSION,
        "summary": {
            "files_scanned": report.files_scanned,
            "findings": len(report.findings),
            "suppressed": report.suppressed,
            "baselined": report.baselined,
            "by_severity": report.counts_by_severity(),
        },
        "findings": [finding.to_dict() for finding in report.findings],
        "errors": list(report.errors),
    }
    return _json.dumps(payload, indent=2) + "\n"
