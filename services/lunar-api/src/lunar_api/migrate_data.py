"""Copy and verify local data before switching the unified API configuration."""

from __future__ import annotations

import argparse
import json
import os
import socket
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from dotenv import set_key

from .config import PROJECT_ROOT, ROLES, Settings, repository_root, resolve_path


def require_stopped(port: int) -> None:
    for number in sorted({port, 8000, 8001, 4319, 4321}):
        with socket.socket() as connection:
            connection.settimeout(0.2)
            if connection.connect_ex(("127.0.0.1", number)) == 0:
                raise RuntimeError(f"Stop the business API on port {number} before migrating data.")


def write_data_config(path: Path, target: Path) -> Path | None:
    """Atomically update one value while retaining all other config and a backup."""
    path = path.absolute()
    if any(item.is_symlink() or item.is_junction() for item in (path, *path.parents)):
        raise ValueError("The API configuration cannot use a symlink or junction.")
    path, target = path.resolve(), target.resolve()
    if path.exists() and not path.is_file():
        raise ValueError("The API configuration must be a regular file.")
    path.parent.mkdir(parents=True, exist_ok=True)
    previous = path.read_bytes() if path.exists() else None
    backup = None
    if previous is not None:
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        backup = path.with_name(path.name + ".before-data-migration-" + stamp)
        with backup.open("xb") as stream:
            stream.write(previous)
    descriptor, temporary = tempfile.mkstemp(
        prefix=".env.data-migration-", suffix=".tmp", dir=path.parent
    )
    candidate = Path(temporary)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(previous or b"# Local runtime data; model configuration is unchanged.\n")
        try:
            value = os.path.relpath(target, PROJECT_ROOT).replace(os.sep, "/")
        except ValueError:
            value = target.as_posix()
        set_key(str(candidate), "DATA_DIR", value, quote_mode="always")
        if path.exists() and path.read_bytes() != previous:
            raise RuntimeError("API configuration changed during migration; switch aborted.")
        if not path.exists() and previous is not None:
            raise RuntimeError("API configuration disappeared during migration; switch aborted.")
        os.replace(candidate, path)
    finally:
        candidate.unlink(missing_ok=True)
    return backup


def discover_archives(repository: Path | None) -> dict[str, Path]:
    if repository is None:
        return {}
    candidates = {
        "demos/from-review/search": repository / "services/legal-search/.data-demo/from-review",
        "demos/from-review/loop": repository / "services/rsi-memory/.data-demo/from-review",
        "reports/browser-evaluations": repository / "frontend/.cache/evaluations-browser",
    }
    return {name: path for name, path in candidates.items() if path.is_dir()}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--target", type=Path, help="destination; defaults to the unified data root"
    )
    parser.add_argument("--apply", action="store_true", help="copy, verify and switch DATA_DIR")
    parser.add_argument(
        "--include-archives",
        action="store_true",
        help="retain demos and controlled browser evaluation evidence separately",
    )
    args = parser.parse_args(argv)
    settings = Settings()
    target = resolve_path(args.target, PROJECT_ROOT) if args.target else settings.data_dir
    sources = dict(settings.paths)
    archives = discover_archives(repository_root()) if args.include_archives else {}
    plan = {
        "target": str(target),
        "sources": {role: str(path) for role, path in sources.items()},
        "archives": {name: str(path) for name, path in archives.items()},
    }
    if not args.apply:
        print(json.dumps({"status": "plan", **plan}, indent=2, ensure_ascii=False))
        return 0
    if all(sources[role].resolve() == (target / role).resolve() for role in ROLES):
        print(json.dumps({"status": "already-configured", **plan}, indent=2, ensure_ascii=False))
        return 0
    require_stopped(settings.port)
    from .data_migration import migrate_data

    report = migrate_data(sources, target, archives=archives)
    require_stopped(settings.port)
    backup = write_data_config(PROJECT_ROOT / ".env", target)
    actual = Settings()
    if actual.paths != {role: target / role for role in ROLES}:
        raise RuntimeError(
            "Environment configuration overrides DATA_DIR; copied data is intact "
            "but the switch needs correction."
        )
    summary = {
        "status": "migrated",
        **plan,
        "migrationId": report["migrationId"],
        "configBackup": str(backup) if backup else None,
        "roles": {
            role: {key: item[key] for key in ("fileCount", "databaseCount", "totalBytes")}
            for role, item in report["roles"].items()
        },
        "archiveCount": len(report.get("archives", {})),
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
