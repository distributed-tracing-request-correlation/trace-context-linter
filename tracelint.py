#!/usr/bin/env python3
"""Thin shim so the linter can be run as ./tracelint.py from a clone.

Equivalent to ``python -m tracelint``.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from tracelint.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
