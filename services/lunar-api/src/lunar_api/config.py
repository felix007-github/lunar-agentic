"""One configuration boundary, including read-only discovery of existing local data."""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path

from lunar_gateway import load_config


def project_root() -> Path:
    source = Path(__file__).resolve().parents[2]
    return source if (source / "pyproject.toml").is_file() else Path.cwd().resolve()


PROJECT_ROOT = project_root()
ROLES = {
    "documents": "core-service",
    "studio": "orchestrator",
    "search": "legal-search",
}


def repository_root() -> Path | None:
    for parent in (PROJECT_ROOT, *PROJECT_ROOT.parents):
        if (parent / "services").is_dir() and (parent / "contracts").is_dir():
            return parent
    return None


def resolve_path(value: str | Path, base: Path) -> Path:
    path = Path(value).expanduser()
    return (path if path.is_absolute() else base / path).resolve()


class Settings:
    def __init__(
        self,
        data_dir: str | Path | None = None,
        *,
        host: str | None = None,
        port: int | None = None,
        frontend_port: int | None = None,
        tools_mcp_url: str | None = None,
        studio_config: Mapping | None = None,
        search_config: Mapping | None = None,
        env_file: str | Path | None = PROJECT_ROOT / ".env",
        environ: Mapping[str, str] | None = None,
        legacy: bool = True,
    ):
        environment = dict(os.environ if environ is None else environ)
        local = load_config(Path(env_file), environ={}) if env_file is not None else {}
        if environment.get("AI_ENV_FILE"):
            local.update(load_config(Path(environment["AI_ENV_FILE"]), environ={}))
        values = {**local, **environment}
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
            raise ValueError("The local platform requires 127.0.0.1 and valid API/frontend ports.")
        self.origins = [
            f"http://127.0.0.1:{self.frontend_port}",
            f"http://localhost:{self.frontend_port}",
        ]
        self.tools_mcp_url = tools_mcp_url or values.get(
            "TOOLS_MCP_URL", "http://127.0.0.1:4322/mcp"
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
        unified_ready = all((self.data_dir / role).is_dir() for role in ROLES)
        repository = detected_repository if legacy else None
        old_roots = (
            {role: repository / "services" / name for role, name in ROLES.items()}
            if repository
            else {}
        )
        old = {
            role: load_config(path / ".env", environ={})
            for role, path in old_roots.items()
            if path.is_dir()
        }

        def role_config(role: str, overrides: Mapping | None = None) -> dict:
            prefix = role.upper() + "_"
            result = dict(old.get(role, {}))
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
        self.paths = {}
        for role in ROLES:
            override = values.get(role.upper() + "_DATA_DIR") if explicit_data is None else None
            path = resolve_path(override, PROJECT_ROOT) if override else self.data_dir / role
            if not override and explicit_data is None and not unified_ready and role in old_roots:
                old_root = old_roots[role]
                key = {
                    "documents": "DATA_DIR",
                    "studio": "DATA_DIR",
                    "search": "LEGAL_DATA_DIR",
                }[role]
                previous = resolve_path(
                    old.get(role, {}).get(key)
                    or ("data" if role in ("documents", "studio") else ".data"),
                    old_root,
                )
                if previous.is_dir():
                    path = previous
            self.paths[role] = path

    @property
    def studio(self):
        from lunar_api.studio.core.config import Settings as StudioSettings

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
