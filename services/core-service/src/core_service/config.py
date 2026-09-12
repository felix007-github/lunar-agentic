"""Application settings, loaded from environment / .env via pydantic-settings."""

from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration. Override any field with an env var of the same name."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Server
    host: str = "127.0.0.1"
    port: int = 8000
    reload: bool = True

    # CORS — origins allowed to call the API (the frontend dev server, etc.).
    cors_origins: list[str] = [
        "http://localhost:5173",
        "http://localhost:5000",
        "http://10.123.4.202:10050",
    ]

    # Where uploaded PDFs / produced HTML live. Stub store uses this for exports.
    data_dir: str = "data"


settings = Settings()
