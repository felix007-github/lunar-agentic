"""Build wheel/sdist artifacts and exercise their installed MCP transports in isolation.

Run with this service's Python after ``uv sync --locked``. No package is published;
all environments, builds and copied tests live in an automatically removed system
temporary directory. ``--offline`` requires the locked dependencies and build
backend to have been cached by setup.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import zipfile
from email.parser import Parser
from pathlib import Path

SERVICE = Path(__file__).resolve().parents[1]
REPOSITORY = SERVICE.parents[1]


def run(arguments, *, directory, environment, capture=False):
    result = subprocess.run(
        [str(argument) for argument in arguments],
        cwd=directory,
        env=environment,
        check=True,
        text=True,
        encoding="utf-8",
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
        timeout=240,
    )
    return result.stdout if capture else None


def metadata(project):
    return tomllib.loads((project / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]


def assert_metadata(wheel, expected_name):
    with zipfile.ZipFile(wheel) as archive:
        names = [
            name for name in archive.namelist() if name.endswith(".dist-info/METADATA")
        ]
        if len(names) != 1:
            raise AssertionError(f"Expected one wheel metadata file: {wheel.name}")
        package = Parser().parsestr(archive.read(names[0]).decode("utf-8"))
        if package["Name"] != expected_name:
            raise AssertionError(f"Unexpected wheel project name: {package['Name']}")
        requirements = package.get_all("Requires-Dist", [])
        if any(
            " @ " in requirement or "file:" in requirement.lower()
            for requirement in requirements
        ):
            raise AssertionError(
                f"Wheel dependencies must not point to source paths: {requirements}"
            )
        forbidden = (
            "legal-search",
            "legal_search",
            "lunar-legal-tools",
            "rsi-memory",
            "langgraph",
            "fastapi",
        )
        if any(
            requirement.lower().startswith(forbidden) for requirement in requirements
        ):
            raise AssertionError(
                f"Tools wheel must be independent of Agent and former library packages: {requirements}"
            )
        if not any(
            name.startswith("lunar_tools/capabilities/legal/catalog.py")
            for name in archive.namelist()
        ):
            raise AssertionError(
                "The capability implementation is missing from the single service wheel"
            )


def python_at(environment):
    return environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def check_install(uv, wheel, label, scratch, environment, requirements, tests):
    directory = scratch / label
    directory.mkdir()
    venv = directory / "venv"
    run(
        [uv, "--no-config", "venv", "--python", sys.executable, venv],
        directory=directory,
        environment=environment,
    )
    python = python_at(venv)
    # pylock retains exact versions, wheel URLs and hashes from the service lock.
    # Unlike a fresh index resolution this also works offline with cached wheels
    # when the registry's discovery metadata has expired or was never cached.
    run(
        [uv, "--no-config", "pip", "sync", "--python", python, requirements],
        directory=directory,
        environment=environment,
    )
    run(
        [
            uv,
            "--no-config",
            "pip",
            "install",
            "--python",
            python,
            "--no-deps",
            wheel,
        ],
        directory=directory,
        environment=environment,
    )
    run(
        [uv, "--no-config", "pip", "check", "--python", python],
        directory=directory,
        environment=environment,
    )
    installed_environment = dict(
        environment,
        LEGAL_TOOLS_EXPECT_INSTALLED="1",
        LEGAL_TOOLS_REPO_ROOT=str(REPOSITORY),
    )
    run(
        [python, "-I", "-B", "-m", "unittest", "discover", "-s", tests, "-q"],
        directory=directory,
        environment=installed_environment,
    )
    print(
        f"PASS: {label} artifacts run stdio and HTTP from a non-editable isolated installation.",
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--offline",
        action="store_true",
        help="use only cached locked/build dependencies",
    )
    arguments = parser.parse_args()
    uv = shutil.which("uv")
    if uv is None:
        parser.error("uv must be available on PATH")
    temporary_root = Path(tempfile.gettempdir()).resolve()
    if temporary_root.is_relative_to(REPOSITORY):
        parser.error(
            "system TEMP must be outside this repository for distribution isolation"
        )
    environment = {
        name: os.environ[name]
        for name in (
            "SYSTEMROOT",
            "WINDIR",
            "COMSPEC",
            "PATH",
            "PATHEXT",
            "TEMP",
            "TMP",
            "HOME",
            "USERPROFILE",
            "APPDATA",
            "LOCALAPPDATA",
            "UV_CACHE_DIR",
            "UV_OFFLINE",
        )
        if name in os.environ
    }
    environment.update(
        PYTHONUTF8="1",
        PYTHONIOENCODING="utf-8",
        PYTHONDONTWRITEBYTECODE="1",
        UV_PYTHON_DOWNLOADS="never",
    )
    if arguments.offline:
        environment["UV_OFFLINE"] = "1"
    # Keep the existing cache available after redirecting profile/config directories.
    environment["UV_CACHE_DIR"] = run(
        [uv, "--no-config", "cache", "dir"],
        directory=temporary_root,
        environment=environment,
        capture=True,
    ).strip()
    with tempfile.TemporaryDirectory(prefix="lunar-legal-distribution-") as temporary:
        scratch = Path(temporary).resolve()
        if scratch.is_relative_to(REPOSITORY):
            raise AssertionError(
                "Distribution test directory must be outside the repository"
            )
        environment.update(
            {
                name: str(scratch)
                for name in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA")
            }
        )
        requirements = scratch / "pylock.toml"
        run(
            [
                uv,
                "export",
                "--project",
                SERVICE,
                "--locked",
                "--no-dev",
                "--format",
                "pylock.toml",
                "--no-emit-project",
                "--no-emit-local",
                "--no-header",
                "--output-file",
                requirements,
            ],
            directory=scratch,
            environment=environment,
            capture=True,
        )
        requirements_text = requirements.read_text(encoding="utf-8")
        if any(
            marker in requirements_text
            for marker in ("editable", "file:", str(REPOSITORY), "../", "..\\")
        ):
            raise AssertionError(
                "Third-party requirements export contains a repository source dependency"
            )
        artifacts = scratch / "artifacts"
        rebuilt = scratch / "rebuilt"
        service_name = metadata(SERVICE)["name"]
        for project in (SERVICE,):
            run(
                [
                    uv,
                    "--no-config",
                    "build",
                    "--no-sources",
                    "--out-dir",
                    artifacts,
                    project,
                ],
                directory=scratch,
                environment=environment,
            )
        wheels = sorted(artifacts.glob("*.whl"))
        sdists = sorted(artifacts.glob("*.tar.gz"))
        if len(wheels) != 1 or len(sdists) != 1:
            raise AssertionError(
                "The Tools service must produce one wheel and one sdist"
            )
        for sdist in sdists:
            run(
                [
                    uv,
                    "--no-config",
                    "build",
                    "--no-sources",
                    "--wheel",
                    "--out-dir",
                    rebuilt,
                    sdist,
                ],
                directory=scratch,
                environment=environment,
            )
        rebuilt_wheels = sorted(rebuilt.glob("*.whl"))
        for paths in (wheels, rebuilt_wheels):
            if len(paths) != 1:
                raise AssertionError(
                    "The source distribution must independently rebuild into a wheel"
                )
            for wheel in paths:
                assert_metadata(wheel, service_name)
        # Copy only tests, never the source package. Module paths are asserted
        # to belong to the new environment by the same transport tests used in development.
        tests = scratch / "protocol-tests"
        shutil.copytree(
            SERVICE / "tests",
            tests,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )
        for label, paths in (("wheel", wheels), ("sdist", rebuilt_wheels)):
            check_install(
                uv,
                paths[0],
                label,
                scratch,
                environment,
                requirements,
                tests,
            )
    print(
        "PASS: single-service wheel/sdist metadata and independently installed MCP wire protocols.",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
