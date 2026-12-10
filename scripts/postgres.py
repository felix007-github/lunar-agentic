"""Manage this project's loopback-only PostgreSQL, without a Windows service."""

from __future__ import annotations

import argparse
import base64
import hashlib
import ipaddress
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT / "data" / "postgres"
RUNTIME = ROOT / ".runtime" / "postgresql"
PACKAGE = "postgresql-18.7-3-windows-x64-binaries.zip"
PACKAGE_SHA256 = "94467cc84fef454fd38706fe22596065bf3deab6e45e3514e8aeae5111db6523"
CREATION_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def private_json(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp-" + secrets.token_hex(8))
    try:
        temporary.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")
        temporary.chmod(0o600)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def configuration() -> dict:
    path = STATE / "connection.json"
    if not path.is_file():
        raise RuntimeError("Run `uv run scripts/postgres.py init` first.")
    return json.loads(path.read_text(encoding="utf-8"))


def _identifier(value: object, label: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", value):
        raise RuntimeError(f"Invalid PostgreSQL {label} in data/postgres/connection.json.")
    return value


def _sql_literal(value: str) -> str:
    return value.replace("'", "''")


def database_url(
    value: dict, *, administrator: bool = False, testing: bool = False
) -> str:
    user = value["admin_user"] if administrator else value["user"]
    password = value["admin_password"] if administrator else value["password"]
    database = "postgres" if administrator else value["database"]
    if testing:
        database = value.get("test_database", "lunar_agentic_test")
        if database == value["database"]:
            raise RuntimeError(
                "The test database must differ from the application database."
            )
    return (
        "postgresql://"
        + urllib.parse.quote(user, safe="")
        + ":"
        + urllib.parse.quote(password, safe="")
        + f"@127.0.0.1:{value['port']}/{database}"
    )


def run_binary(name: str, arguments: list[str], *, query: str | None = None, env=None):
    binary = RUNTIME / "bin" / (name + (".exe" if os.name == "nt" else ""))
    if not binary.is_file():
        raise RuntimeError(
            "PostgreSQL runtime missing; run `uv run scripts/postgres.py install`."
        )
    # A daemon can inherit pg_ctl's pipe handles and keep communicate() waiting
    # after pg_ctl exits. Its own output is already directed to postgres.log.
    daemon_start = name == "pg_ctl" and "start" in arguments
    if daemon_start and os.name == "nt":
        # ShellExecute starts the long-lived server independently of the
        # short-lived command host. Wait only for pg_ctl, not its daemon tree.
        def powershell_literal(value):
            return "'" + value.replace("'", "''") + "'"

        command = (
            "$process = Start-Process -FilePath "
            + powershell_literal(str(binary))
            + " -ArgumentList "
            + powershell_literal(subprocess.list2cmdline(arguments))
            + " -WindowStyle Hidden -PassThru; $process.WaitForExit(); exit $process.ExitCode"
        )
        encoded = base64.b64encode(command.encode("utf-16le")).decode("ascii")
        return subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-EncodedCommand",
                encoded,
            ],
            text=True,
            capture_output=True,
            env=env,
            check=False,
            creationflags=CREATION_FLAGS,
        )
    return subprocess.run(
        [str(binary), *arguments],
        check=False,
        input=query,
        text=True,
        stdout=subprocess.DEVNULL if daemon_start else subprocess.PIPE,
        stderr=subprocess.DEVNULL if daemon_start else subprocess.PIPE,
        env=env,
        creationflags=CREATION_FLAGS,
    )


def _binary(name: str) -> Path:
    return RUNTIME / "bin" / (name + (".exe" if os.name == "nt" else ""))


def _installed() -> bool:
    return _binary("postgres").is_file()


def _posix_bindirs() -> list[Path]:
    """Locate PostgreSQL binaries from pg_config, Homebrew, or PATH."""
    candidates: list[Path] = []
    pg_config = shutil.which("pg_config")
    if pg_config:
        result = subprocess.run(
            [pg_config, "--bindir"], capture_output=True, text=True, check=False
        )
        if result.returncode == 0 and result.stdout.strip():
            candidates.append(Path(result.stdout.strip()))
    brew = shutil.which("brew")
    if brew:
        for formula in ("postgresql@18", "postgresql@17", "postgresql@16", "postgresql"):
            result = subprocess.run(
                [brew, "--prefix", formula], capture_output=True, text=True, check=False
            )
            if result.returncode == 0 and result.stdout.strip():
                candidates.append(Path(result.stdout.strip()) / "bin")
    postgres = shutil.which("postgres")
    if postgres:
        candidates.append(Path(postgres).resolve().parent)
    seen: set[Path] = set()
    unique: list[Path] = []
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved not in seen:
            seen.add(resolved)
            unique.append(candidate)
    return unique


def _link_runtime(bindir: Path) -> None:
    link = RUNTIME / "bin"
    RUNTIME.mkdir(parents=True, exist_ok=True)
    if link.is_symlink() or link.is_file():
        link.unlink()
    elif link.is_dir():
        try:
            link.rmdir()
        except OSError as error:
            raise RuntimeError(
                f"{link} is a non-empty directory; remove it or point it at {bindir}."
            ) from error
    link.symlink_to(bindir, target_is_directory=True)


def _install_windows_runtime() -> None:
    package_dir = ROOT / ".codex-temp" / "postgresql-package"
    package_dir.mkdir(parents=True, exist_ok=True)
    package_path = package_dir / PACKAGE
    if not package_path.is_file():
        urllib.request.urlretrieve(
            "https://get.enterprisedb.com/postgresql/" + PACKAGE, package_path
        )
    with package_path.open("rb") as stream:
        package_digest = hashlib.file_digest(stream, "sha256").hexdigest()
    if package_digest != PACKAGE_SHA256:
        raise RuntimeError("PostgreSQL archive checksum verification failed.")
    RUNTIME.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(package_path) as archive:
        for member in archive.infolist():
            parts = Path(member.filename).parts
            if not parts or parts[0] != "pgsql" or ".." in parts:
                raise RuntimeError("Unexpected PostgreSQL archive entry.")
            if len(parts) == 1:
                continue
            destination = RUNTIME.joinpath(*parts[1:])
            if member.is_dir():
                destination.mkdir(parents=True, exist_ok=True)
            else:
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(archive.read(member))
    print("Installed verified PostgreSQL runtime inside .runtime/postgresql.")


def install() -> None:
    if _installed():
        print("Project PostgreSQL runtime is already installed.")
        return
    if os.name == "nt":
        _install_windows_runtime()
        return
    required = ("postgres", "initdb", "pg_ctl", "psql")
    for bindir in _posix_bindirs():
        if all((bindir / name).is_file() for name in required):
            _link_runtime(bindir)
            print(f"Linked project PostgreSQL runtime to {bindir}.")
            return
    raise RuntimeError(
        "PostgreSQL binaries were not found. Install PostgreSQL 18 first "
        "(macOS: brew install postgresql@18; Linux: use your package manager), "
        "then rerun `uv run scripts/postgres.py install`."
    )


def start() -> None:
    value = configuration()
    cluster = STATE / "cluster"
    status = run_binary("pg_ctl", ["-D", str(cluster), "status"])
    if status.returncode == 0:
        print("Project PostgreSQL is already running.")
        return
    result = run_binary(
        "pg_ctl",
        [
            "-D",
            str(cluster),
            "-l",
            str(STATE / "postgres.log"),
            "-w",
            "-t",
            "30",
            "-o",
            f"-h 127.0.0.1 -p {value['port']}",
            "start",
        ],
    )
    if result.returncode:
        raise RuntimeError(
            "PostgreSQL did not start; inspect data/postgres/postgres.log."
        )
    print(f"Project PostgreSQL is running on 127.0.0.1:{value['port']}.")


def initialize(port: int) -> None:
    if not 1024 <= port <= 65535:
        raise ValueError("Choose an unprivileged port between 1024 and 65535.")
    STATE.mkdir(parents=True, exist_ok=True)
    path = STATE / "connection.json"
    if not path.exists():
        private_json(
            path,
            {
                "port": port,
                "database": "lunar_agentic",
                "user": "lunar",
                "password": secrets.token_urlsafe(32),
                "admin_user": "lunar_admin",
                "admin_password": secrets.token_urlsafe(32),
            },
        )
    value = configuration()
    value.setdefault("test_database", "lunar_agentic_test")
    private_json(path, value)
    cluster = STATE / "cluster"
    if not (cluster / "PG_VERSION").exists():
        password_file = STATE / "init-password.tmp"
        password_file.write_text(value["admin_password"], encoding="utf-8")
        password_file.chmod(0o600)
        try:
            result = run_binary(
                "initdb",
                [
                    "-D",
                    str(cluster),
                    "-U",
                    value["admin_user"],
                    "--encoding=UTF8",
                    "--locale=C",
                    "--auth=scram-sha-256",
                    "--pwfile=" + str(password_file),
                ],
            )
        finally:
            password_file.unlink(missing_ok=True)
        if result.returncode:
            # initdb receives no password in argv; its diagnostics are safe to show.
            raise RuntimeError(
                "PostgreSQL initialization failed: " + result.stderr[-2000:]
            )
        with (cluster / "postgresql.conf").open("a", encoding="utf-8") as stream:
            stream.write("\nlisten_addresses = '127.0.0.1'\n")
            stream.write(
                f"port = {value['port']}\nshared_buffers = '64MB'\nmax_connections = 60\n"
            )
    start()
    environment = {**os.environ, "PGPASSWORD": value["admin_password"]}
    arguments = [
        "-X",
        "-v",
        "ON_ERROR_STOP=1",
        "-h",
        "127.0.0.1",
        "-p",
        str(value["port"]),
        "-U",
        value["admin_user"],
        "-d",
        "postgres",
    ]
    # Names come from the private connection record; identifiers are validated
    # and quoted, and passwords never leave stdin/environment.
    role_name = _identifier(value["user"], "application role")
    database_name = _identifier(value["database"], "database")
    test_name = _identifier(
        value.get("test_database", "lunar_agentic_test"), "test database"
    )
    password = _sql_literal(value["password"])
    role_result = run_binary(
        "psql",
        arguments,
        env=environment,
        query=(
            f"SELECT 'CREATE ROLE \"{role_name}\" LOGIN PASSWORD ''{password}''' "
            f"WHERE NOT EXISTS (SELECT FROM pg_roles "
            f"WHERE rolname='{_sql_literal(role_name)}')\\gexec\n"
        ),
    )
    database_result = (
        run_binary(
            "psql",
            arguments,
            env=environment,
            query=(
                f"SELECT 'CREATE DATABASE \"{database_name}\" OWNER \"{role_name}\"' "
                f"WHERE NOT EXISTS (SELECT FROM pg_database "
                f"WHERE datname='{_sql_literal(database_name)}')\\gexec\n"
            ),
        )
        if role_result.returncode == 0
        else None
    )
    if role_result.returncode or database_result is None or database_result.returncode:
        raise RuntimeError(
            "Could not initialize the project database and application role."
        )
    testing_database = run_binary(
        "psql",
        arguments,
        env=environment,
        query=(
            f"SELECT 'CREATE DATABASE \"{test_name}\" OWNER \"{role_name}\"' "
            f"WHERE NOT EXISTS (SELECT FROM pg_database "
            f"WHERE datname='{_sql_literal(test_name)}')\\gexec\n"
        ),
    )
    if testing_database.returncode:
        raise RuntimeError(
            "Could not initialize the isolated PostgreSQL test database."
        )
    print(
        "Project database initialized. Private connection settings: data/postgres/connection.json."
    )


def configure() -> None:
    value = configuration()
    marker = STATE / "migration-current.json"
    report = (
        json.loads(marker.read_text(encoding="utf-8")) if marker.is_file() else None
    )
    if report is None:
        prefix = "lunar"
        # Without an existing migration record, configure only an empty database.
        # Existing data must never be mistaken for a fresh installation.
        proof = (
            "SELECT CASE WHEN NOT EXISTS (SELECT 1 FROM pg_class c "
            "JOIN pg_namespace n ON n.oid=c.relnamespace "
            "WHERE n.nspname NOT LIKE 'pg_%' AND n.nspname!='information_schema' "
            "AND c.relkind IN ('r','p','v','m','S')) THEN 1 ELSE 0 END;\n"
        )
    else:
        prefix, proof = _migration_proof(value, report)
    verified = run_binary(
        "psql",
        [
            "-X",
            "-t",
            "-A",
            "-v",
            "ON_ERROR_STOP=1",
            "-h",
            "127.0.0.1",
            "-p",
            str(value["port"]),
            "-U",
            value["user"],
            "-d",
            value["database"],
        ],
        query=proof,
        env={**os.environ, "PGPASSWORD": value["password"]},
    )
    if verified.returncode or verified.stdout.strip() != "1":
        raise RuntimeError(
            "The database must be empty or match its verified migration record before configuration."
        )
    path = ROOT / "services" / "lunar-api" / ".env"
    content = path.read_text(encoding="utf-8") if path.exists() else ""
    settings = {"DATABASE_URL": database_url(value), "DATABASE_SCHEMA_PREFIX": prefix}
    lines = content.splitlines()
    for key, item in settings.items():
        lines = [line for line in lines if not line.startswith(key + "=")]
        lines.append(key + "=" + item)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    path.chmod(0o600)
    print("Configured lunar-api to use the project PostgreSQL database.")


def _migration_proof(value: dict, report: dict) -> tuple[str, str]:
    prefix = report.get("schemaPrefix", "")
    if not report.get("verified") or not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", prefix):
        raise RuntimeError(
            "Migrate and verify existing data before configuring the API."
        )
    target = dict(report.get("target", {}))
    try:
        target["host"] = str(ipaddress.ip_interface(target.get("host", "")).ip)
    except ValueError:
        raise RuntimeError(
            "The verified migration belongs to a different PostgreSQL database."
        ) from None
    if target != {
        "database": value["database"],
        "host": "127.0.0.1",
        "port": value["port"],
    }:
        raise RuntimeError(
            "The verified migration belongs to a different PostgreSQL database."
        )
    migration_id = report.get("id", "")
    if not re.fullmatch(r"pg-[a-f0-9]{32}", migration_id):
        raise RuntimeError("Invalid migration report.")
    return prefix, (
        f"SELECT 1 FROM \"{prefix}_metadata\".migrations WHERE id='{migration_id}';\n"
    )


def test_database() -> int:
    value = configuration()
    test_url = database_url(value, testing=True)
    python = (
        ROOT
        / "services"
        / "lunar-api"
        / ".venv"
        / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    )
    if not python.is_file():
        raise RuntimeError("Install lunar-api's development dependencies first.")
    start()
    environment = {
        **os.environ,
        "TEST_DATABASE_URL": test_url,
        "DATABASE_URL": "",
    }
    return subprocess.run(
        [str(python), "-m", "pytest", "-q", "--tb=short", "-p", "no:cacheprovider"],
        cwd=ROOT / "services" / "lunar-api",
        env=environment,
        check=False,
        stdout=sys.stdout,
        stderr=sys.stderr,
        creationflags=CREATION_FLAGS,
    ).returncode


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=("install", "init", "start", "status", "stop", "configure", "test"),
    )
    parser.add_argument("--port", type=int, default=55432)
    options = parser.parse_args(argv)
    try:
        if options.action == "install":
            install()
        elif options.action == "init":
            initialize(options.port)
        elif options.action == "start":
            start()
        elif options.action == "configure":
            configure()
        elif options.action == "test":
            return test_database()
        else:
            arguments = ["-D", str(STATE / "cluster")]
            arguments += (
                ["status"]
                if options.action == "status"
                else ["-m", "fast", "-w", "stop"]
            )
            result = run_binary("pg_ctl", arguments)
            print(result.stdout.strip() or "Project PostgreSQL is stopped.")
            return result.returncode
    except (OSError, ValueError, RuntimeError) as error:
        print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
