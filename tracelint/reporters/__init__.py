"""Output formats. Each reporter exposes ``render(report, color=...) -> str``."""

from __future__ import annotations

from . import github, json, sarif, text

REPORTERS = {
    "text": text.render,
    "json": json.render,
    "sarif": sarif.render,
    "github": github.render,
}

FORMATS = tuple(REPORTERS)

__all__ = ["REPORTERS", "FORMATS", "text", "json", "sarif", "github"]
