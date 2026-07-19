"""File discovery, analyzer dispatch, suppression and baseline handling."""

from __future__ import annotations

import fnmatch
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from .config import Config
from .rules import js_rules, python_rules
from .rules.base import ALL_RULE_IDS, Finding, FileContext, severity_rank, sort_findings

PY_EXTENSIONS = {".py", ".pyi"}
JS_EXTENSIONS = js_rules.JS_EXTENSIONS

SUPPRESS_RE = re.compile(
    r"(?:#|//)\s*tracelint:\s*ignore(?P<file>-file)?(?:\[(?P<ids>[^\]]*)\])?",
    re.IGNORECASE,
)


class EngineError(Exception):
    pass


@dataclass
class Report:
    findings: list[Finding] = field(default_factory=list)
    files_scanned: int = 0
    suppressed: int = 0
    baselined: int = 0
    errors: list[str] = field(default_factory=list)

    def counts_by_severity(self) -> dict[str, int]:
        counts = {"error": 0, "warning": 0, "info": 0}
        for finding in self.findings:
            counts[finding.severity] += 1
        return counts

    def worst_severity(self) -> str | None:
        if not self.findings:
            return None
        return max((f.severity for f in self.findings), key=severity_rank)


def _is_excluded(path: Path, patterns: tuple[str, ...], root: Path) -> bool:
    text = path.as_posix()
    try:
        relative = path.resolve().relative_to(root).as_posix()
    except ValueError:
        relative = text
    for pattern in patterns:
        if fnmatch.fnmatch(text, pattern) or fnmatch.fnmatch(relative, pattern):
            return True
        if fnmatch.fnmatch(path.name, pattern):
            return True
    return False


def discover_files(paths: list[str], config: Config) -> list[Path]:
    """Expand the given paths into a sorted list of analyzable files."""
    root = Path.cwd().resolve()
    found: list[Path] = []
    seen: set[Path] = set()
    for raw in paths:
        path = Path(raw)
        if not path.exists():
            raise EngineError(f"path does not exist: {raw}")
        if path.is_file():
            if path.resolve() not in seen:
                seen.add(path.resolve())
                found.append(path)
            continue
        for dirpath, dirnames, filenames in os.walk(path):
            directory = Path(dirpath)
            dirnames[:] = [
                d
                for d in sorted(dirnames)
                if not _is_excluded(directory / d, config.exclude, root)
            ]
            for filename in sorted(filenames):
                candidate = directory / filename
                if candidate.suffix not in PY_EXTENSIONS | JS_EXTENSIONS:
                    continue
                if _is_excluded(candidate, config.exclude, root):
                    continue
                resolved = candidate.resolve()
                if resolved in seen:
                    continue
                seen.add(resolved)
                found.append(candidate)
    return found


def parse_suppressions(lines: list[str]) -> tuple[dict[int, set[str] | None], set[str] | None]:
    """Return per-line suppressions and any file-level suppression.

    A value of ``None`` means "all rules"; a set means those rule ids only.
    """
    per_line: dict[int, set[str] | None] = {}
    file_level: set[str] | None = None
    file_level_set = False
    for index, line in enumerate(lines, start=1):
        match = SUPPRESS_RE.search(line)
        if not match:
            continue
        raw_ids = match.group("ids")
        ids: set[str] | None
        if raw_ids is None or not raw_ids.strip():
            ids = None
        else:
            ids = {part.strip().upper() for part in raw_ids.split(",") if part.strip()}
        if match.group("file"):
            if not file_level_set:
                file_level, file_level_set = ids, True
            elif ids is not None and file_level is not None:
                file_level |= ids
            else:
                file_level = None
            continue
        existing = per_line.get(index, "missing")
        if existing == "missing":
            per_line[index] = ids
        elif existing is None or ids is None:
            per_line[index] = None
        else:
            per_line[index] = existing | ids
    return per_line, (file_level if file_level_set else "none")  # type: ignore[return-value]


def _suppressed(finding: Finding, per_line: dict, file_level) -> bool:
    if file_level != "none":
        if file_level is None or finding.rule_id in file_level:
            return True
    span = range(finding.line, (finding.end_line or finding.line) + 1)
    for lineno in span:
        if lineno in per_line:
            ids = per_line[lineno]
            if ids is None or finding.rule_id in ids:
                return True
    return False


def load_baseline(path: str) -> set[str]:
    file = Path(path)
    if not file.is_file():
        raise EngineError(f"baseline file not found: {path}")
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise EngineError(f"cannot read baseline {path}: {exc}") from exc
    fingerprints = data.get("fingerprints") if isinstance(data, dict) else data
    if not isinstance(fingerprints, list):
        raise EngineError(f"{path}: expected a 'fingerprints' list")
    return set(fingerprints)


def write_baseline(path: str, findings: list[Finding]) -> None:
    payload = {
        "version": 1,
        "fingerprints": sorted({f.fingerprint() for f in findings}),
    }
    Path(path).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def analyze_file(path: Path, enabled: set[str]) -> tuple[list[Finding], list[str]]:
    try:
        source = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return [], [f"{path}: cannot read ({exc})"]
    ctx = FileContext(path=path.as_posix(), source=source)
    if path.suffix in PY_EXTENSIONS:
        findings = python_rules.analyze(ctx)
    elif path.suffix in JS_EXTENSIONS:
        findings = js_rules.analyze(ctx)
    else:
        return [], []
    per_line, file_level = parse_suppressions(ctx.lines)
    kept: list[Finding] = []
    for finding in findings:
        if finding.rule_id not in enabled:
            continue
        if _suppressed(finding, per_line, file_level):
            _mark_suppressed(finding)
        kept.append(finding)
    return kept, []


_SUPPRESSED_ATTR = "_tracelint_suppressed"


def _mark_suppressed(finding: Finding) -> Finding:
    setattr(finding, _SUPPRESSED_ATTR, True)
    return finding


def is_suppressed(finding: Finding) -> bool:
    return getattr(finding, _SUPPRESSED_ATTR, False)


def run(paths: list[str], config: Config) -> Report:
    """Analyze every file under *paths* and return a filtered report."""
    enabled = config.enabled_rules()
    unknown = enabled - set(ALL_RULE_IDS)
    if unknown:
        raise EngineError(f"unknown rule id(s): {', '.join(sorted(unknown))}")

    report = Report()
    baseline = load_baseline(config.baseline) if config.baseline else set()
    minimum = severity_rank(config.severity)

    for path in discover_files(paths, config):
        report.files_scanned += 1
        findings, errors = analyze_file(path, enabled)
        report.errors.extend(errors)
        for finding in findings:
            if is_suppressed(finding):
                report.suppressed += 1
                continue
            if finding.fingerprint() in baseline:
                report.baselined += 1
                continue
            if severity_rank(finding.severity) < minimum:
                continue
            report.findings.append(finding)

    report.findings = sort_findings(report.findings)
    return report
