"""Compose local test stores from explicit settings, without deployment discovery."""

from fastapi import FastAPI

from lunar_api.app import create_user_app as production_app
from lunar_api.config import Settings
from tests.database import database_for, isolate_settings_directory


def create_app(settings: Settings, *, overrides: dict | None = None) -> FastAPI:
    overrides = dict(overrides or {})
    if overrides.get("database") is None:
        overrides["database"] = database_for(settings.data_dir)
    return production_app(settings, overrides=overrides)


def documents_app(data_dir, *, database=None):
    from tests.applications.documents import create_app as factory

    database = database or database_for(data_dir)
    database.bind_file_root(data_dir)
    return factory(data_dir, database=database)


def studio_app(settings, *args, database=None, **kwargs):
    from tests.applications.studio import create_app as factory

    settings = isolate_settings_directory(settings)
    return factory(settings, *args, database=database or database_for(settings.data_dir), **kwargs)
