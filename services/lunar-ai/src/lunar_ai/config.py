"""Explicit AI configuration; API clients only use URL and an internal credential."""

from __future__ import annotations

import os
import secrets
import time
from collections.abc import Mapping
from pathlib import Path

from lunar_ai.integrations.models.config import load_config


def repository_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "services").is_dir() and (parent / "contracts").is_dir():
            return parent
    return Path.cwd().resolve()


def internal_token(environ: Mapping[str, str] | None = None) -> str:
    values = os.environ if environ is None else environ
    if values.get("LUNAR_AI_TOKEN"):
        token = values["LUNAR_AI_TOKEN"]
        if len(token) < 24 or not token.isascii() or any(not 33 <= ord(c) <= 126 for c in token):
            raise ValueError("LUNAR_AI_TOKEN must contain at least 24 printable ASCII characters.")
        return token
    root = Path(values.get("LUNAR_INTERNAL_DIR", repository_root() / "data/.internal"))
    if not root.is_absolute():
        raise ValueError("LUNAR_INTERNAL_DIR must be an absolute path shared by API and AI.")
    root.mkdir(parents=True, exist_ok=True)
    target = root / "ai-service.token"
    try:
        fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        for _ in range(100):
            token = target.read_text(encoding="ascii").strip()
            if len(token) >= 32:
                if not token.isascii() or any(not 33 <= ord(c) <= 126 for c in token):
                    raise ValueError(
                        "The internal AI credential file must contain printable ASCII."
                    ) from None
                return token
            time.sleep(0.01)
        raise ValueError("The internal AI credential file is incomplete.") from None
    token = secrets.token_urlsafe(48)
    with os.fdopen(fd, "w", encoding="ascii") as handle:
        handle.write(token)
    return token


def configuration_layers(environ=None, env_file=None):
    environment = dict(os.environ if environ is None else environ)
    root = repository_root()
    source = Path(env_file) if env_file else root / "services/lunar-api/.env"
    layers = [load_config(source, environ={})]
    dedicated = root / "services/lunar-ai/.env"
    if env_file is None and dedicated.is_file():
        layers.append(load_config(dedicated, environ={}))
    if environment.get("AI_ENV_FILE"):
        layers.append(load_config(Path(environment["AI_ENV_FILE"]), environ={}))
    layers.append(environment)
    return layers


def role_values(layers, role):
    if role not in ("search", "studio"):
        raise ValueError("Unsupported model role.")
    result = {}
    prefixes = ("STUDIO_", "SEARCH_", "DOCUMENTS_")
    prefix = role.upper() + "_"
    for layer in layers:
        result.update({key: value for key, value in layer.items() if not key.startswith(prefixes)})
        result.update(
            {key[len(prefix) :]: value for key, value in layer.items() if key.startswith(prefix)}
        )
    return result


def public_model_config(role, *, environ=None, env_file=None):
    keys = {
        "AI_PROVIDER",
        "AI_GATEWAY_ENDPOINT",
        "AI_BASE_URL",
        "AI_MODEL",
        "AI_TIMEOUT_MS",
        "AI_MAX_RETRIES",
        "RETRIEVAL_PROVIDER",
        "QDRANT_COLLECTION",
    }
    return {
        key: value
        for key, value in role_values(configuration_layers(environ, env_file), role).items()
        if key in keys
    }


def public_service_config(*, environ=None, env_file=None):
    """Non-secret shared budgets, with the same layer order as the AI worker."""
    values = {}
    for layer in configuration_layers(environ, env_file):
        values.update(layer)
    return {key: values[key] for key in ("SEARCH_MODEL_CONCURRENCY",) if key in values}


class Settings:
    def __init__(self, *, environ=None, env_file=None):
        environment = dict(os.environ if environ is None else environ)
        all_layers = configuration_layers(environment, env_file)
        values = {}
        for layer in all_layers:
            values.update(layer)
        allowed = (
            "AI_",
            "QDRANT_",
            "RETRIEVAL_",
            "LUNAR_AI_",
            "LUNAR_INTERNAL_",
            "STUDIO_AI_",
            "STUDIO_QDRANT_",
            "STUDIO_RETRIEVAL_",
            "SEARCH_AI_",
        )
        self.layers = [
            {key: value for key, value in layer.items() if key.startswith(allowed)}
            for layer in all_layers
        ]
        self.values = {key: value for key, value in values.items() if key.startswith(allowed)}
        self.host = "127.0.0.1"
        self.port = int(environment.get("LUNAR_AI_PORT", values.get("LUNAR_AI_PORT", 8100)))
        if not 1 <= self.port <= 65535:
            raise ValueError("LUNAR_AI_PORT must be a valid port.")
        self.token = internal_token(values)
        self.concurrency = int(values.get("LUNAR_AI_CONCURRENCY", 8))
        if not 1 <= self.concurrency <= 64:
            raise ValueError("LUNAR_AI_CONCURRENCY must be between 1 and 64.")
        self.search_model_concurrency = int(values.get("SEARCH_MODEL_CONCURRENCY", 2))
        if not 1 <= self.search_model_concurrency <= 64:
            raise ValueError("SEARCH_MODEL_CONCURRENCY must be between 1 and 64.")

    def role_config(self, role):
        return role_values(self.layers, role)

    @property
    def studio(self):
        from lunar_ai.runtime.studio.config import Settings as StudioSettings

        class ScopedSettings(StudioSettings):
            @classmethod
            def settings_customise_sources(
                cls,
                settings_cls,
                init_settings,
                env_settings,
                dotenv_settings,
                file_secret_settings,
            ):
                return (init_settings,)

        allowed = {name.upper() for name in StudioSettings.model_fields}
        values = {
            key.lower(): value
            for key, value in self.role_config("studio").items()
            if key in allowed
        }
        return ScopedSettings(_env_file=None, **values)


def client_configuration() -> dict:
    values = {}
    for layer in configuration_layers():
        values.update(layer)
    return {
        "base_url": values.get("LUNAR_AI_URL", "http://127.0.0.1:8100"),
        "token": internal_token(values),
    }
