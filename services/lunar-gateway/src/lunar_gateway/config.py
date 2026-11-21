"""Explicit dotenv inheritance; never chooses an application's configuration file."""

import os
from collections.abc import Mapping
from pathlib import Path

from dotenv import dotenv_values


def load_config(local_env_file: Path, *, environ: Mapping[str, str] | None = None) -> dict:
    def read(path, seen):
        path = Path(path).resolve()
        if path in seen or len(seen) >= 4:
            raise ValueError("AI_ENV_FILE reference cycle or maximum depth exceeded.")
        local = dict(dotenv_values(path, encoding="utf-8-sig"))
        reference = local.get("AI_ENV_FILE")
        inherited = read(path.parent / reference, seen | {path}) if reference else {}
        return {**inherited, **local}

    environment = dict(os.environ if environ is None else environ)
    config = read(local_env_file, set())
    if environment.get("AI_ENV_FILE"):
        config.update(read(environment["AI_ENV_FILE"], set()))
    return {**config, **environment}
