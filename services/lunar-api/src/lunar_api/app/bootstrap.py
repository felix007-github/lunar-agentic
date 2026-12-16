"""Read startup options and compose the production application."""

import argparse
import os
from contextlib import closing
from getpass import GetPassWarning, getpass
from warnings import catch_warnings, simplefilter

from fastapi import FastAPI

from lunar_api.common.errors import ServiceError
from lunar_api.config import Settings
from lunar_api.services.auth.service import AuthService
from lunar_api.storage.database import PostgresDatabase

from .components import PlatformComponents, UserComponents
from .server import platform_app, run_server, user_app


def create_app(settings: Settings | None = None, *, overrides: dict | None = None) -> FastAPI:
    """Create the public platform entry with authenticated tenant dispatch."""
    return platform_app(PlatformComponents(settings or Settings(), overrides=overrides))


def create_user_app(
    settings: Settings | None = None,
    *,
    database: PostgresDatabase | None = None,
    overrides: dict | None = None,
    model_capacity=None,
) -> FastAPI:
    """Create the application for one authenticated tenant."""
    return user_app(
        UserComponents(
            settings or Settings(),
            database=database,
            overrides=overrides,
            model_capacity=model_capacity,
        )
    )


def _initialize_admin(settings: Settings, username: str) -> dict:
    if not settings.database_url:
        raise ValueError("DATABASE_URL is required to initialize an administrator.")
    try:
        with catch_warnings():
            simplefilter("error", GetPassWarning)
            password = getpass("Administrator password: ")
            confirmation = getpass("Confirm password: ")
    except (GetPassWarning, EOFError) as error:
        raise ValueError("Use an interactive terminal with hidden password input.") from error
    if password != confirmation:
        raise ValueError("The passwords do not match.")
    with closing(
        PostgresDatabase(settings.database_url, settings.database_schema_prefix)
    ) as database:
        created = AuthService(database).initialize_first_admin(username, password)
    if created is None:
        raise ValueError("The account table is not empty. Use an existing administrator account.")
    return created


def main():
    defaults = Settings()
    parser = argparse.ArgumentParser(description="Unified Lunar Agent API")
    parser.add_argument("--host", default=defaults.host)
    parser.add_argument("--port", type=int, default=defaults.port)
    parser.add_argument("--data-dir")
    parser.add_argument("--reload", action=argparse.BooleanOptionalAction, default=False)
    parser.add_argument(
        "--init-admin", metavar="USERNAME", help="Initialize an empty account table."
    )
    arguments = parser.parse_args()
    if arguments.init_admin is not None:
        try:
            created = _initialize_admin(defaults, arguments.init_admin)
        except (ServiceError, ValueError) as error:
            parser.error(str(error))
        print(f"Administrator {created['username']} created.")
        return
    os.environ["HOST"] = arguments.host
    os.environ["LUNAR_API_PORT"] = str(arguments.port)
    if arguments.data_dir:
        os.environ["DATA_DIR"] = arguments.data_dir
    run_server(
        host=arguments.host,
        port=arguments.port,
        reload=arguments.reload,
        postgres_configured=bool(defaults.database_url),
    )
