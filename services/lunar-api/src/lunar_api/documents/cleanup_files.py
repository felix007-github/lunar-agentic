"""Preview expired orphan files; pass --apply to reclaim them."""

from __future__ import annotations

import argparse
import json
import math
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path

from .config import default_data_dir
from .storage import Store


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--older-than-hours", type=float, default=24)
    parser.add_argument("--apply", action="store_true", help="Delete the listed orphan files.")
    args = parser.parse_args(argv)
    if not math.isfinite(args.older_than_hours) or args.older_than_hours < 0:
        parser.error("--older-than-hours must be a finite, non-negative number")
    try:
        retention = timedelta(hours=args.older_than_hours)
    except OverflowError:
        parser.error("--older-than-hours is too large")
    directory = default_data_dir() if args.data_dir is None else args.data_dir
    data_dir = directory.expanduser().resolve()
    if not (data_dir / "lunar-agent.db").is_file():
        parser.error(f"No existing lunar-agent database found in {data_dir}")
    report = Store(data_dir).cleanup_unreferenced_files(
        older_than=retention,
        dry_run=not args.apply,
    )
    print(json.dumps({"data_dir": str(data_dir), **report}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
