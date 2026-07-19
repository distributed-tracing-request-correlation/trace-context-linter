"""SARIF 2.1.0 reporter, suitable for GitHub code scanning upload."""

from __future__ import annotations

import json as _json

from .. import __version__
from ..engine import Report
from ..rules.base import ALL_RULE_IDS, RULES

SARIF_VERSION = "2.1.0"
SCHEMA = "https://json.schemastore.org/sarif-2.1.0.json"

# GitHub code scanning understands note/warning/error.
LEVELS = {"info": "note", "warning": "warning", "error": "error"}


def _rule_descriptor(rule_id: str) -> dict:
    rule = RULES[rule_id]
    return {
        "id": rule.id,
        "name": rule.name.replace("-", " ").title().replace(" ", ""),
        "shortDescription": {"text": rule.name},
        "fullDescription": {"text": rule.message},
        "help": {
            "text": f"{rule.message}\n\nSee: {rule.url}",
            "markdown": f"{rule.message}\n\n[Further reading]({rule.url})",
        },
        "helpUri": rule.url,
        "defaultConfiguration": {"level": LEVELS[rule.severity]},
        "properties": {"tags": ["distributed-tracing", "observability"]},
    }


def render(report: Report, color: bool = False) -> str:
    results = []
    for finding in report.findings:
        results.append(
            {
                "ruleId": finding.rule_id,
                "ruleIndex": ALL_RULE_IDS.index(finding.rule_id),
                "level": LEVELS[finding.severity],
                "message": {"text": finding.message},
                "locations": [
                    {
                        "physicalLocation": {
                            "artifactLocation": {
                                "uri": finding.path,
                                "uriBaseId": "%SRCROOT%",
                            },
                            "region": {
                                "startLine": finding.line,
                                "startColumn": finding.column,
                                "snippet": {"text": finding.snippet.strip()},
                            },
                        }
                    }
                ],
                "partialFingerprints": {
                    "tracelintFingerprint/v1": finding.fingerprint()
                },
            }
        )

    payload = {
        "$schema": SCHEMA,
        "version": SARIF_VERSION,
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "tracelint",
                        "informationUri": "https://www.distributed-tracing.com/",
                        "version": __version__,
                        "rules": [_rule_descriptor(rid) for rid in ALL_RULE_IDS],
                    }
                },
                "results": results,
            }
        ],
    }
    return _json.dumps(payload, indent=2) + "\n"
