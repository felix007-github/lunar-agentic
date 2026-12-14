"""Preview expired orphan files; pass --apply to reclaim them."""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
from collections.abc import Sequence
from contextlib import ExitStack, closing
from datetime import timedelta
from pathlib import Path
from uuid import UUID

try:
    from lunar_api import config
    from lunar_api.repositories.documents.store import Store
    from lunar_api.runtime.tenancy import user_settings
    from lunar_api.storage.database import (
        DATABASE_ERRORS,
        PostgresDatabase,
        table_columns,
    )
except ModuleNotFoundError as error:
    if __name__ != "__main__" or error.name != "lunar_api":
        raise
    api_project = Path(__file__).resolve().parents[1] / "services" / "lunar-api"
    api_python = api_project / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not api_python.is_file():
        raise SystemExit(
            "Lunar API dependencies are missing. Run `uv run --locked scripts/setup.py` first."
        ) from None
    raise SystemExit(
        subprocess.run(
            [str(api_python), "-I", "-B", str(Path(__file__).resolve()), *sys.argv[1:]],
            check=False,
        ).returncode
    ) from None


def _require_existing_postgres(database: PostgresDatabase, parser: argparse.ArgumentParser) -> None:
    message = (
        "No existing PostgreSQL Documents metadata found; initialize or migrate it "
        "before running file cleanup."
    )
    try:
        with closing(database.existing_connection("documents")) as connection:
            for table in ("files", "chat_messages"):
                if not table_columns(connection, table):
                    parser.error(message)
            if not table_columns(connection, "html_documents") and not table_columns(
                connection, "review_cases"
            ):
                parser.error(message)
    except ValueError:
        parser.error(message)


def _user_identifier(value: str) -> str:
    if not re.fullmatch(r"[0-9a-f]{32}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", value):
        raise argparse.ArgumentTypeError("--user-id must be a lowercase UUID account identifier")
    return UUID(value).hex


def _account_settings(database, settings, identifier, parser):
    try:
        with closing(database.existing_connection("auth", mapping_rows=True)) as connection:
            if not {"id", "storage_prefix"} <= table_columns(connection, "users"):
                parser.error("Existing account metadata is required for --user-id cleanup.")
            row = connection.execute(
                "SELECT id,storage_prefix FROM users WHERE id=?", (identifier,)
            ).fetchone()
    except ValueError:
        parser.error("Existing account metadata is required for --user-id cleanup.")
    if row is None:
        parser.error("No account matches --user-id; file cleanup stopped.")
    try:
        return user_settings(
            settings,
            database,
            {"id": row["id"], "storagePrefix": row["storage_prefix"]},
        )
    except ValueError:
        parser.error("The account storage identity is invalid; file cleanup stopped.")


def _data_directory(settings, override, parser):
    directory = settings.paths["documents"] if override is None else override
    data_dir = directory.expanduser().resolve()
    if data_dir != settings.paths["documents"].resolve():
        parser.error(
            "PostgreSQL cleanup requires the configured documents directory for the selected user."
        )
    return data_dir


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument(
        "--user-id",
        type=_user_identifier,
        help="Clean this account's own files; defaults to the original administrator workspace.",
    )
    parser.add_argument("--older-than-hours", type=float, default=24)
    parser.add_argument("--apply", action="store_true", help="Delete the listed orphan files.")
    args = parser.parse_args(argv)
    if not math.isfinite(args.older_than_hours) or args.older_than_hours < 0:
        parser.error("--older-than-hours must be a finite, non-negative number")
    try:
        retention = timedelta(hours=args.older_than_hours)
    except OverflowError:
        parser.error("--older-than-hours is too large")
    settings = config.Settings()
    if not settings.database_url:
        parser.error("DATABASE_URL is required; file cleanup only uses PostgreSQL metadata.")
    data_dir = _data_directory(settings, args.data_dir, parser) if args.user_id is None else None
    with ExitStack() as stack:
        try:
            database = PostgresDatabase(
                settings.database_url, schema_prefix=settings.database_schema_prefix
            )
            stack.callback(database.close)
            if args.user_id is not None:
                selected = _account_settings(database, settings, args.user_id, parser)
                data_dir = _data_directory(selected, args.data_dir, parser)
                if selected.database_schema_prefix != database.schema_prefix:
                    database = PostgresDatabase(
                        settings.database_url,
                        schema_prefix=selected.database_schema_prefix,
                    )
                    stack.callback(database.close)
            try:
                database.validate_file_root(data_dir)
            except ValueError:
                parser.error("Document directory does not match the migrated database.")
            _require_existing_postgres(database, parser)
            report = Store(data_dir, database=database).cleanup_unreferenced_files(
                older_than=retention,
                dry_run=not args.apply,
            )
        except DATABASE_ERRORS:
            parser.error("PostgreSQL is unavailable; file cleanup stopped.")
    print(
        json.dumps(
            {
                "data_dir": str(data_dir),
                "database": "postgresql",
                "user_id": args.user_id,
                **report,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
