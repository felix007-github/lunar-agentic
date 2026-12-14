"""Remove local dependencies and caches from the working tree.

The default invocation is a dry run; nothing is deleted until ``--apply`` is
passed. Runtime data under ``data/``, environment files and Git metadata are
never touched.

Examples::

    uv run --no-sync scripts/clean.py                 # preview caches/build
    uv run --no-sync scripts/clean.py --apply         # delete caches/build
    uv run --no-sync scripts/clean.py --caches --apply # delete caches
    uv run --no-sync scripts/clean.py --build --apply  # delete build outputs
    uv run --no-sync scripts/clean.py --deps --apply   # delete node_modules and .venv
    uv run --no-sync scripts/clean.py --all --apply   # deps + caches + build
    uv run --no-sync scripts/clean.py --global --apply --yes
"""

from __future__ import annotations

import argparse
import os
import shutil
import socket
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PLATFORM_PORTS = (8000, 8100, 5100)

DEPENDENCY_DIRS = {"node_modules", ".venv"}
CACHE_DIRS = {
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    ".turbo",
    ".vite",
    ".parcel-cache",
    ".pnpm-store",
    ".uv-cache",
}
BUILD_DIRS = {"dist", "build", "coverage"}
CACHE_SUFFIXES = (".pyc", ".pyo", ".eslintcache")
BUILD_SUFFIXES = (".tsbuildinfo",)

# Directories that must never be removed or descended into.
PROTECTED_TOP_LEVEL = {"data", ".git", "outputs"}
GLOBAL_TARGETS = (
    Path.home() / ".cache" / "puppeteer",
    Path.home() / "Library" / "Caches" / "puppeteer",
    Path.home() / ".cache" / "ms-playwright",
)


class CleanError(RuntimeError):
    pass


def _protected(path: Path) -> bool:
    try:
        relative = path.relative_to(ROOT)
    except ValueError:
        return True
    return bool(relative.parts) and relative.parts[0] in PROTECTED_TOP_LEVEL


def _scan_dir_names(names: set[str], *, prune: set[str]) -> list[Path]:
    found: list[Path] = []
    for current, dirnames, _ in os.walk(ROOT):
        current_path = Path(current)
        kept: list[str] = []
        for name in dirnames:
            child = current_path / name
            if _protected(child) or name in prune:
                continue
            if name in names:
                found.append(child)
                continue
            kept.append(name)
        dirnames[:] = kept
    return found


def _scan_files(suffixes: tuple[str, ...], *, prune: set[str]) -> list[Path]:
    found: list[Path] = []
    for current, dirnames, filenames in os.walk(ROOT):
        current_path = Path(current)
        dirnames[:] = [
            name
            for name in dirnames
            if not _protected(current_path / name) and name not in prune
        ]
        for name in filenames:
            if name.endswith(suffixes):
                found.append(current_path / name)
    return found


def _size(path: Path) -> int:
    try:
        if path.is_symlink() or path.is_file():
            return path.lstat().st_size
    except OSError:
        return 0
    total = 0
    for current, _, filenames in os.walk(path):
        for name in filenames:
            try:
                total += (Path(current) / name).lstat().st_size
            except OSError:
                continue
    return total


def _human(size: int) -> str:
    value = float(size)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{value:.1f} GB"


def _remove(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink(missing_ok=True)
        return

    def on_error(function, target, _error) -> None:
        os.chmod(target, 0o700)
        function(target)

    shutil.rmtree(path, onexc=on_error)


def _platform_port() -> int | None:
    for port in PLATFORM_PORTS:
        with socket.socket() as sock:
            sock.settimeout(0.2)
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return port
    return None


def _confirm(prompt: str) -> bool:
    if not sys.stdin.isatty():
        return False
    return input(prompt).strip().lower() in {"y", "yes"}


def _collect(options: argparse.Namespace) -> list[tuple[str, Path]]:
    selected: list[tuple[str, Path]] = []
    if options.deps or options.all:
        for path in _scan_dir_names(DEPENDENCY_DIRS, prune=set()):
            selected.append(("deps", path))
    if options.caches or options.all:
        for path in _scan_dir_names(CACHE_DIRS, prune=DEPENDENCY_DIRS):
            selected.append(("cache", path))
        for path in _scan_files(CACHE_SUFFIXES, prune=DEPENDENCY_DIRS | CACHE_DIRS):
            selected.append(("cache", path))
    if options.build or options.all:
        for path in _scan_dir_names(
            BUILD_DIRS, prune=DEPENDENCY_DIRS | {"docs", "contracts"}
        ):
            selected.append(("build", path))
        for path in _scan_files(BUILD_SUFFIXES, prune=DEPENDENCY_DIRS):
            selected.append(("build", path))
    paths = {path for _, path in selected}
    return sorted(
        (item for item in selected if paths.isdisjoint(item[1].parents)),
        key=lambda item: str(item[1]),
    )


def _global_candidates() -> list[Path]:
    return [path for path in GLOBAL_TARGETS if path.is_dir()]


def _run_global() -> bool:
    failed = False
    for command in (("pnpm", "store", "prune"), ("uv", "cache", "clean")):
        if shutil.which(command[0]) is None:
            print(f"skip: {command[0]} not found")
            continue
        label = " ".join(command)
        print(f"run: {label}")
        try:
            subprocess.run(command, cwd=ROOT, check=True)
        except (OSError, subprocess.CalledProcessError) as error:
            failed = True
            print(f"failed  {label}: {error}", file=sys.stderr)
    return failed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Remove local dependencies and caches; dry run unless --apply."
    )
    parser.add_argument(
        "--apply", action="store_true", help="actually delete the listed paths"
    )
    parser.add_argument(
        "--deps", action="store_true", help="include node_modules and .venv"
    )
    parser.add_argument("--caches", action="store_true", help="include tool caches")
    parser.add_argument(
        "--build", action="store_true", help="include dist/build/coverage"
    )
    parser.add_argument("--all", action="store_true", help="deps + caches + build")
    parser.add_argument(
        "--global",
        dest="global_caches",
        action="store_true",
        help="prune pnpm store, clean uv cache and remove browser downloads",
    )
    parser.add_argument(
        "--yes", action="store_true", help="skip the confirmation prompt"
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="allow dependency cleanup while the platform runs",
    )
    options = parser.parse_args(argv)

    if not any(
        (
            options.deps,
            options.caches,
            options.build,
            options.all,
            options.global_caches,
        )
    ):
        options.caches = True
        options.build = True

    candidates = _collect(options)
    targets = _global_candidates() if options.global_caches else []
    total = sum(_size(path) for _, path in candidates) + sum(
        _size(path) for path in targets
    )

    print(f"repository: {ROOT}")
    print(f"mode: {'apply' if options.apply else 'dry run'}")
    print()
    for group, path in candidates:
        print(f"  [{group:5}] {_human(_size(path)):>10}  {path.relative_to(ROOT)}")
    for path in targets:
        print(f"  [global] {_human(_size(path)):>9}  {path}")
    print()
    print(f"total: {_human(total)}")
    print("kept:  data/, .git/, outputs/, .env files")
    print()

    if not options.apply:
        print("nothing deleted; pass --apply to remove the listed paths")
        return 0

    if (
        (options.deps or options.all)
        and (port := _platform_port()) is not None
        and not options.force
    ):
        raise CleanError(
            f"platform is running on port {port}; stop it first or pass --force"
        )

    if (
        (options.deps or options.all or options.global_caches)
        and not options.yes
        and not _confirm("delete dependencies/global caches? type 'yes' to continue: ")
    ):
        raise CleanError("aborted; no changes made")

    removed = 0
    failed = False
    for _, path in candidates:
        try:
            size = _size(path)
            _remove(path)
            removed += size
            print(f"removed {_human(size):>10}  {path.relative_to(ROOT)}")
        except OSError as error:
            failed = True
            print(f"failed  {path}: {error}", file=sys.stderr)

    if options.global_caches:
        if _run_global():
            failed = True
        for path in targets:
            try:
                size = _size(path)
                _remove(path)
                removed += size
                print(f"removed {_human(size):>10}  {path}")
            except OSError as error:
                failed = True
                print(f"failed  {path}: {error}", file=sys.stderr)

    print()
    print(f"reclaimed: {_human(removed)}")
    return int(failed)


def run(argv: list[str] | None = None) -> int:
    try:
        return main(argv)
    except CleanError as error:
        print(f"clean: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(run())
