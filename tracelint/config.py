"""Configuration loading for tracelint.

Precedence, lowest to highest:

1. built-in defaults
2. ``[tool.tracelint]`` in ``pyproject.toml``
3. ``.tracelint.toml`` (``[tracelint]`` table, or top-level keys)
4. a file passed with ``--config``
5. command-line flags
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

try:  # Python 3.11+
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - only on 3.10
    try:
        import tomli as tomllib  # type: ignore[no-redef]
    except ModuleNotFoundError:  # pragma: no cover
        tomllib = None  # type: ignore[assignment]

from .rules.base import ALL_RULE_IDS, SEVERITY_ORDER

DEFAULT_EXCLUDES = (
    "**/.git/**",
    "**/.hg/**",
    "**/node_modules/**",
    "**/.venv/**",
    "**/venv/**",
    "**/__pycache__/**",
    "**/dist/**",
    "**/build/**",
    "**/site-packages/**",
    "**/*.min.js",
)

CONFIG_FILENAMES = (".tracelint.toml", "pyproject.toml")

_KNOWN_KEYS = {
    "select",
    "ignore",
    "exclude",
    "severity",
    "format",
    "baseline",
    "exit_zero",
    "color",
}


class ConfigError(Exception):
    """Raised when a config file is unreadable or contains bad values."""


@dataclass
class Config:
    select: tuple[str, ...] = ALL_RULE_IDS
    ignore: tuple[str, ...] = ()
    exclude: tuple[str, ...] = DEFAULT_EXCLUDES
    severity: str = "info"
    format: str = "text"
    baseline: str | None = None
    exit_zero: bool = False
    color: bool = True
    source: str | None = None

    def enabled_rules(self) -> set[str]:
        return set(self.select) - set(self.ignore)


def _normalise_ids(value, key: str) -> tuple[str, ...]:
    if isinstance(value, str):
        value = [part.strip() for part in value.split(",") if part.strip()]
    if not isinstance(value, list):
        raise ConfigError(f"{key} must be a list of rule ids")
    ids = tuple(str(item).upper() for item in value)
    unknown = [rule_id for rule_id in ids if rule_id not in ALL_RULE_IDS]
    if unknown:
        raise ConfigError(f"unknown rule id(s) in {key}: {', '.join(unknown)}")
    return ids


def _apply_table(config: Config, table: dict, source: str) -> Config:
    unknown = set(table) - _KNOWN_KEYS
    if unknown:
        raise ConfigError(
            f"{source}: unknown option(s): {', '.join(sorted(unknown))}"
        )
    updates: dict = {"source": source}
    if "select" in table:
        updates["select"] = _normalise_ids(table["select"], "select")
    if "ignore" in table:
        updates["ignore"] = _normalise_ids(table["ignore"], "ignore")
    if "exclude" in table:
        value = table["exclude"]
        if not isinstance(value, list):
            raise ConfigError(f"{source}: exclude must be a list of glob patterns")
        updates["exclude"] = DEFAULT_EXCLUDES + tuple(str(v) for v in value)
    if "severity" in table:
        value = str(table["severity"])
        if value not in SEVERITY_ORDER:
            raise ConfigError(
                f"{source}: severity must be one of {', '.join(SEVERITY_ORDER)}"
            )
        updates["severity"] = value
    if "format" in table:
        updates["format"] = str(table["format"])
    if "baseline" in table:
        updates["baseline"] = str(table["baseline"])
    if "exit_zero" in table:
        updates["exit_zero"] = bool(table["exit_zero"])
    if "color" in table:
        updates["color"] = bool(table["color"])
    return replace(config, **updates)


def _read_toml(path: Path) -> dict:
    if tomllib is None:  # pragma: no cover - only on 3.10 without tomli
        raise ConfigError(
            "reading TOML config needs Python 3.11+ (tomllib) or the 'tomli' "
            f"package; cannot read {path}"
        )
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except OSError as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"invalid TOML in {path}: {exc}") from exc


def _table_from(path: Path) -> dict | None:
    data = _read_toml(path)
    if path.name == "pyproject.toml":
        table = data.get("tool", {}).get("tracelint")
        return table if isinstance(table, dict) else None
    if isinstance(data.get("tracelint"), dict):
        return data["tracelint"]
    return data or None


def discover(start: Path) -> Path | None:
    """Walk upwards from *start* looking for a config file."""
    start = start.resolve()
    candidates = [start] if start.is_dir() else [start.parent]
    candidates.extend(candidates[0].parents)
    for directory in candidates:
        for name in CONFIG_FILENAMES:
            candidate = directory / name
            if candidate.is_file():
                try:
                    if _table_from(candidate) is not None:
                        return candidate
                except ConfigError:
                    raise
    return None


def load(explicit: str | None = None, start: Path | None = None) -> Config:
    """Load configuration, either from *explicit* or by discovery from *start*."""
    config = Config()
    if explicit:
        path = Path(explicit)
        if not path.is_file():
            raise ConfigError(f"config file not found: {explicit}")
        table = _table_from(path)
        if table is None:
            raise ConfigError(f"{path}: no [tracelint] or [tool.tracelint] table")
        return _apply_table(config, table, str(path))

    found = discover(start or Path.cwd())
    if found is None:
        return config
    table = _table_from(found)
    if table is None:
        return config
    return _apply_table(config, table, str(found))
