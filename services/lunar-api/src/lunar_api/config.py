"""One configuration boundary for PostgreSQL, files and model adapters."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit

from lunar_ai.config import public_model_config, public_service_config
from lunar_ai.integrations.models.config import load_config

from lunar_api.common.company_aliases import CompanyAliases


def project_root() -> Path:
    source = Path(__file__).resolve().parents[2]
    return source if (source / "pyproject.toml").is_file() else Path.cwd().resolve()


PROJECT_ROOT = project_root()
ROLES = ("documents", "studio", "search")


def repository_root() -> Path | None:
    for parent in (PROJECT_ROOT, *PROJECT_ROOT.parents):
        if (parent / "services").is_dir() and (parent / "contracts").is_dir():
            return parent
    return None


def resolve_path(value: str | Path, base: Path) -> Path:
    path = Path(value).expanduser()
    return (path if path.is_absolute() else base / path).resolve()


def _public_https_origin(value: str) -> str | None:
    value = value.strip()
    if not value:
        return None
    error = "LUNAR_PUBLIC_ORIGIN must be one HTTPS origin with a domain and optional port."
    try:
        url = urlsplit(value)
        port = url.port
    except ValueError as exc:
        raise ValueError(error) from exc
    domain = url.hostname or ""
    authority = domain if port is None else f"{domain}:{port}"
    label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    if (
        url.scheme != "https"
        or url.netloc.lower() != authority
        or len(domain) > 253
        or not re.fullmatch(rf"{label}(?:\.{label})*", domain)
        or url.path not in ("", "/")
        or port == 0
        or any(char.isspace() or char in "?#" for char in value)
    ):
        raise ValueError(error)
    return f"https://{domain}" if port in (None, 443) else f"https://{authority}"


class Settings:
    def __init__(
        self,
        data_dir: str | Path | None = None,
        *,
        host: str | None = None,
        port: int | None = None,
        frontend_port: int | None = None,
        studio_config: Mapping | None = None,
        search_config: Mapping | None = None,
        database_url: str | None = None,
        database_schema_prefix: str | None = None,
        env_file: str | Path | None = PROJECT_ROOT / ".env",
        environ: Mapping[str, str] | None = None,
    ):
        environment = dict(os.environ if environ is None else environ)
        local = load_config(Path(env_file), environ={}) if env_file is not None else {}
        if environment.get("AI_ENV_FILE"):
            local.update(load_config(Path(environment["AI_ENV_FILE"]), environ={}))
        values = {**local, **environment}
        self.database_url = database_url if database_url is not None else values.get("DATABASE_URL")
        self.database_url = self.database_url or None
        self.database_schema_prefix = database_schema_prefix or values.get(
            "DATABASE_SCHEMA_PREFIX", "lunar"
        )
        self.auth_session_hours = int(values.get("AUTH_SESSION_HOURS", 24))
        if not 1 <= self.auth_session_hours <= 168:
            raise ValueError("AUTH_SESSION_HOURS must be between 1 and 168.")
        self.public_origin = _public_https_origin(values.get("LUNAR_PUBLIC_ORIGIN", ""))
        self.auth_registration_enabled = self.public_origin is None
        cookie_secure = values.get(
            "AUTH_COOKIE_SECURE", "true" if self.public_origin else "false"
        ).lower()
        if cookie_secure not in ("true", "false"):
            raise ValueError("AUTH_COOKIE_SECURE must be true or false.")
        self.auth_cookie_secure = cookie_secure == "true"
        local_admin = values.get("AUTH_LOCAL_ADMIN", "false").lower()
        if local_admin not in ("true", "false"):
            raise ValueError("AUTH_LOCAL_ADMIN must be true or false.")
        self.auth_local_admin = local_admin == "true"
        if self.public_origin and (not self.auth_cookie_secure or self.auth_local_admin):
            raise ValueError(
                "LUNAR_PUBLIC_ORIGIN requires AUTH_COOKIE_SECURE=true and AUTH_LOCAL_ADMIN=false."
            )
        if self.database_url and not self.database_url.startswith(("postgresql://", "postgres://")):
            raise ValueError("DATABASE_URL must use PostgreSQL.")
        self.host = host or values.get("HOST", "127.0.0.1")
        self.port = int(
            port if port is not None else values.get("LUNAR_API_PORT", values.get("PORT", 8000))
        )
        self.frontend_port = int(
            frontend_port
            if frontend_port is not None
            else values.get("LUNAR_FRONTEND_PORT", values.get("FRONTEND_PORT", 5100))
        )
        if self.host != "127.0.0.1" or not all(
            1 <= number <= 65535 for number in (self.port, self.frontend_port)
        ):
            raise ValueError("Lunar API requires 127.0.0.1 and valid API/frontend ports.")
        self.origins = (
            [self.public_origin]
            if self.public_origin
            else [
                f"http://127.0.0.1:{self.frontend_port}",
                f"http://localhost:{self.frontend_port}",
            ]
        )
        self.data_bank_company_name = values.get("DATA_BANK_COMPANY_NAME", "lunar科技公司").strip()
        self.data_bank_company_aliases = CompanyAliases.from_json(
            values.get("DATA_BANK_COMPANY_ALIASES", "{}")
        )
        self.search_model_concurrency = int(values.get("SEARCH_MODEL_CONCURRENCY", 2))
        if not 1 <= self.search_model_concurrency <= 64:
            raise ValueError("SEARCH_MODEL_CONCURRENCY must be between 1 and 64.")
        explicit_data = data_dir if data_dir is not None else values.get("DATA_DIR")
        detected_repository = repository_root()
        default_data = (detected_repository or PROJECT_ROOT) / "data"
        self.data_dir = (
            resolve_path(explicit_data, PROJECT_ROOT)
            if explicit_data is not None
            else default_data.resolve()
        )

        def role_config(role: str, overrides: Mapping | None = None) -> dict:
            prefix = role.upper() + "_"
            result = {}
            for layer in (local, environment):
                result.update(
                    {
                        key: value
                        for key, value in layer.items()
                        if not any(key.startswith(name.upper() + "_") for name in ROLES)
                    }
                )
                result.update(
                    {
                        key[len(prefix) :]: value
                        for key, value in layer.items()
                        if key.startswith(prefix)
                    }
                )
            result.update(overrides or {})
            return result

        self.studio_config = role_config("studio", studio_config)
        self.search_config = role_config("search", search_config)
        if env_file is not None and Path(env_file).resolve() == (PROJECT_ROOT / ".env").resolve():
            # Only public model metadata crosses into business configuration.
            # Explicit test/configuration overrides remain authoritative.
            self.studio_config.update(public_model_config("studio", environ=environment))
            self.studio_config.update(studio_config or {})
            self.search_config.update(public_model_config("search", environ=environment))
            self.search_config.update(search_config or {})
            self.search_model_concurrency = int(
                public_service_config(environ=environment).get(
                    "SEARCH_MODEL_CONCURRENCY", self.search_model_concurrency
                )
            )
            if not 1 <= self.search_model_concurrency <= 64:
                raise ValueError("SEARCH_MODEL_CONCURRENCY must be between 1 and 64.")
        for config in (self.studio_config, self.search_config):
            for key in tuple(config):
                if (
                    key.endswith(("_API_KEY", "_TENANT_KEY"))
                    or key == "API_KEY"
                    or key.startswith(("DATABASE_", "AUTH_", "TOOLS_MCP_"))
                ):
                    del config[key]
        self.paths = {}
        for role in ROLES:
            override = values.get(role.upper() + "_DATA_DIR") if explicit_data is None else None
            path = resolve_path(override, PROJECT_ROOT) if override else self.data_dir / role
            self.paths[role] = path

    @property
    def studio(self):
        from lunar_api.runtime.studio.config import Settings as StudioSettings

        class ScopedStudioSettings(StudioSettings):
            @classmethod
            def settings_customise_sources(
                cls,
                settings_cls,
                init_settings,
                env_settings,
                dotenv_settings,
                file_secret_settings,
            ):
                # The root already resolved precedence. Reading process env
                # again would bypass explicit environ={} and role isolation.
                return (init_settings,)

        allowed = {name.upper() for name in StudioSettings.model_fields}
        value = {key.lower(): item for key, item in self.studio_config.items() if key in allowed}
        value.update(
            data_dir=self.paths["studio"],
            host=self.host,
            port=self.port,
            cors_origins=",".join(self.origins),
        )
        return ScopedStudioSettings(_env_file=None, **value)

    def __repr__(self) -> str:
        return (
            f"Settings(host={self.host!r}, port={self.port}, "
            f"frontend_port={self.frontend_port}, data_dir={str(self.data_dir)!r})"
        )
