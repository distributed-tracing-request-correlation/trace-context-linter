"""Command-line interface.

Exit codes:

* ``0`` — no findings at or above the configured severity (or ``--exit-zero``)
* ``1`` — findings were reported
* ``2`` — usage error, bad config, or unreadable path
"""

from __future__ import annotations

import argparse
import dataclasses
import sys
from pathlib import Path

from . import __version__, config as config_module, engine
from .config import Config, ConfigError
from .reporters import FORMATS, REPORTERS
from .reporters.text import supports_color
from .rules.base import ALL_RULE_IDS, RULES, SEVERITY_ORDER

EXIT_OK = 0
EXIT_FINDINGS = 1
EXIT_ERROR = 2

DESCRIPTION = """\
Scan a codebase for places where distributed-trace context is likely dropped.

Python files are analyzed with the standard library ast module. JavaScript and
TypeScript files are analyzed with regex heuristics and are correspondingly
less precise.
"""

EPILOG = """\
examples:
  python -m tracelint src
  python -m tracelint --format sarif --severity warning src > tracelint.sarif
  python -m tracelint --select TC002,TC003 services/
  python -m tracelint --write-baseline .tracelint-baseline.json src

Rule documentation lives in docs/rules.md.
"""


def _split_ids(value: str) -> list[str]:
    return [part.strip().upper() for part in value.split(",") if part.strip()]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tracelint",
        description=DESCRIPTION,
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "paths",
        nargs="*",
        default=["."],
        help="files or directories to scan (default: the current directory)",
    )
    parser.add_argument(
        "--format",
        choices=FORMATS,
        default=None,
        help="output format (default: text)",
    )
    parser.add_argument(
        "--severity",
        choices=SEVERITY_ORDER,
        default=None,
        help="minimum severity to report (default: info)",
    )
    parser.add_argument(
        "--select",
        default=None,
        metavar="IDS",
        help="comma-separated rule ids to enable, e.g. TC002,TC004",
    )
    parser.add_argument(
        "--ignore",
        default=None,
        metavar="IDS",
        help="comma-separated rule ids to disable",
    )
    parser.add_argument(
        "--exclude",
        action="append",
        default=None,
        metavar="GLOB",
        help="glob to skip; repeatable, added to the built-in excludes",
    )
    parser.add_argument(
        "--config",
        default=None,
        metavar="PATH",
        help="explicit config file (.tracelint.toml or pyproject.toml)",
    )
    parser.add_argument(
        "--no-config",
        action="store_true",
        help="ignore any discovered config file",
    )
    parser.add_argument(
        "--baseline",
        default=None,
        metavar="PATH",
        help="baseline JSON file whose findings are suppressed",
    )
    parser.add_argument(
        "--write-baseline",
        default=None,
        metavar="PATH",
        help="write current findings to a baseline file and exit 0",
    )
    parser.add_argument(
        "--exit-zero",
        action="store_true",
        help="always exit 0, even when findings are reported",
    )
    parser.add_argument(
        "--no-color",
        action="store_true",
        help="disable ANSI colour in text output",
    )
    parser.add_argument(
        "--output",
        default=None,
        metavar="PATH",
        help="write the report to a file instead of stdout",
    )
    parser.add_argument(
        "--list-rules",
        action="store_true",
        help="print the rule table and exit",
    )
    parser.add_argument("--version", action="version", version=f"tracelint {__version__}")
    return parser


def _merge(config: Config, args: argparse.Namespace) -> Config:
    updates: dict = {}
    if args.format:
        updates["format"] = args.format
    if args.severity:
        updates["severity"] = args.severity
    if args.select:
        updates["select"] = tuple(_split_ids(args.select))
    if args.ignore:
        updates["ignore"] = tuple(set(config.ignore) | set(_split_ids(args.ignore)))
    if args.exclude:
        updates["exclude"] = tuple(config.exclude) + tuple(args.exclude)
    if args.baseline:
        updates["baseline"] = args.baseline
    if args.exit_zero:
        updates["exit_zero"] = True
    if args.no_color:
        updates["color"] = False
    return dataclasses.replace(config, **updates)


def _list_rules() -> str:
    lines = ["Rule   Severity  Name", "-" * 60]
    for rule_id in ALL_RULE_IDS:
        rule = RULES[rule_id]
        lines.append(f"{rule.id}  {rule.severity:<9} {rule.name}")
        lines.append(f"       {rule.message}")
        lines.append(f"       {rule.url}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.list_rules:
        sys.stdout.write(_list_rules())
        return EXIT_OK

    unknown = [rid for rid in _split_ids(args.select or "") if rid not in ALL_RULE_IDS]
    unknown += [rid for rid in _split_ids(args.ignore or "") if rid not in ALL_RULE_IDS]
    if unknown:
        parser.error(f"unknown rule id(s): {', '.join(sorted(set(unknown)))}")

    paths = args.paths or ["."]

    try:
        if args.no_config:
            base = Config()
        else:
            start = Path(paths[0])
            base = config_module.load(args.config, start=start if start.exists() else None)
        config = _merge(base, args)
    except ConfigError as exc:
        sys.stderr.write(f"tracelint: {exc}\n")
        return EXIT_ERROR

    if config.format not in REPORTERS:
        sys.stderr.write(f"tracelint: unknown format {config.format!r}\n")
        return EXIT_ERROR

    if args.write_baseline:
        config = dataclasses.replace(config, severity="info", baseline=None)

    try:
        report = engine.run(paths, config)
    except engine.EngineError as exc:
        sys.stderr.write(f"tracelint: {exc}\n")
        return EXIT_ERROR

    if args.write_baseline:
        engine.write_baseline(args.write_baseline, report.findings)
        sys.stderr.write(
            f"tracelint: wrote {len(report.findings)} finding(s) to {args.write_baseline}\n"
        )
        return EXIT_OK

    use_color = (
        config.format == "text"
        and config.color
        and not args.no_color
        and not args.output
        and supports_color(sys.stdout)
    )
    output = REPORTERS[config.format](report, use_color)

    if args.output:
        try:
            Path(args.output).write_text(output, encoding="utf-8")
        except OSError as exc:
            sys.stderr.write(f"tracelint: cannot write {args.output}: {exc}\n")
            return EXIT_ERROR
    else:
        sys.stdout.write(output)

    if report.errors and config.format != "text":
        for error in report.errors:
            sys.stderr.write(f"tracelint: {error}\n")

    if config.exit_zero:
        return EXIT_OK
    return EXIT_FINDINGS if report.findings else EXIT_OK


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
