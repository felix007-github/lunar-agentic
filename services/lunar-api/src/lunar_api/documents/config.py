"""Deferred document-path lookup through the application's only settings boundary."""

from pathlib import Path


def default_data_dir() -> Path:
    # Importing this module or using an explicit test/CLI directory must not read
    # a deployment .env. The root resolves configuration only when requested.
    from lunar_api.config import Settings

    return Settings().paths["documents"]
