"""Console entry point for the local platform launcher.

The implementation intentionally stays in ``scripts/dev.py`` so it remains a
standard-library script that can run without an installed package:

    uv run --no-sync scripts/dev.py

This module only adds a discoverable ``uv run lunar-dev`` entry point.
"""

from __future__ import annotations

import runpy
from pathlib import Path


def _repository_root() -> Path:
    start = Path.cwd().resolve()
    for parent in (start, *start.parents):
        if (parent / "scripts" / "dev.py").is_file():
            return parent
    raise SystemExit("lunar-dev must run from inside the lunar-agentic repository.")


def main() -> int:
    module = runpy.run_path(
        str(_repository_root() / "scripts" / "dev.py"),
        run_name="lunar_dev",
    )
    return int(module["main"]())


def clean_main() -> int:
    module = runpy.run_path(
        str(_repository_root() / "scripts" / "clean.py"),
        run_name="lunar_clean",
    )
    return int(module["run"]())
