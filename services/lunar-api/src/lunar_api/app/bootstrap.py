"""Read startup options and compose the production application."""

import argparse
import os

from fastapi import FastAPI

from lunar_api.config import Settings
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


def main():
    defaults = Settings()
    parser = argparse.ArgumentParser(description="Unified Lunar Agent API")
    parser.add_argument("--host", default=defaults.host)
    parser.add_argument("--port", type=int, default=defaults.port)
    parser.add_argument("--data-dir")
    parser.add_argument("--reload", action=argparse.BooleanOptionalAction, default=False)
    arguments = parser.parse_args()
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
