"""Install locked project dependencies and local Git hooks via uv run."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PYTHON_PROJECTS = (
    "services/lunar-gateway",
    "services/lunar-api",
    "services/tools",
    "experiments/dex/api",
)
PNPM_PROJECTS = ("frontend", "experiments/dex/web")


def run(*args: str, cwd: Path = ROOT) -> None:
    env = os.environ.copy()
    if args[0] == "uv":
        env.pop("VIRTUAL_ENV", None)
    subprocess.run(args, cwd=cwd, check=True, env=env)


def install_hooks() -> None:
    is_ci = os.environ.get("CI", "").lower() not in ("", "0", "false")
    if is_ci or os.environ.get("NODE_ENV") == "production":
        print("Skipping local Git hooks in CI/production.", flush=True)
        return

    git = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )
    if git.returncode:
        print("Skipping Git hooks: this source tree has no Git checkout.", flush=True)
        return
    if Path(git.stdout.strip()).resolve() != ROOT:
        raise RuntimeError("Refusing to install hooks into a parent repository.")
    run(sys.executable, "-m", "pre_commit", "install", "--install-hooks")
    hook_path = subprocess.check_output(
        ["git", "rev-parse", "--git-path", "hooks/pre-commit"], cwd=ROOT, text=True
    ).strip()
    hook = (ROOT / hook_path).resolve()
    content = hook.read_text(encoding="utf-8")
    if "export PYTHONUTF8=1" not in content:
        first, rest = content.split("\n", 1)
        hook.write_text(
            first + "\nexport PYTHONUTF8=1\n" + rest, encoding="utf-8", newline="\n"
        )


def main() -> int:
    for tool in ("uv", "git", "node", "pnpm"):
        if shutil.which(tool) is None:
            print(f"Required tool not found: {tool}", file=sys.stderr)
            return 1

    # uv run has already synced the root development tools into this interpreter.
    install_hooks()
    for project in PYTHON_PROJECTS:
        run("uv", "sync", "--locked", "--project", project)

    if os.name == "nt":
        # pnpm is a Windows command shim. Keep the shell command fixed.
        pnpm_install = ("cmd.exe", "/d", "/s", "/c", "pnpm install --frozen-lockfile")
    else:
        pnpm_install = ("pnpm", "install", "--frozen-lockfile")
    for project in PNPM_PROJECTS:
        run(*pnpm_install, cwd=ROOT / project)
    print("Project setup completed.", flush=True)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except subprocess.CalledProcessError as error:
        raise SystemExit(error.returncode) from error
