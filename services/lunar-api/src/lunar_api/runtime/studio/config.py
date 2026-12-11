"""Public Studio feature switches; model and vector credentials belong to AI."""

from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    host: str = "127.0.0.1"
    port: int = Field(default=8001, ge=1, le=65535)
    cors_origins: str = "http://localhost:5100,http://127.0.0.1:5100"
    data_dir: Path = Path("data")
    ai_provider: Literal["none", "gateway"] = "none"
    ai_model: str | None = None
    retrieval_provider: Literal["none", "qdrant"] = "none"
    qdrant_collection: str = Field(
        default="lunar_orchestrator_chunks", min_length=1, max_length=255
    )

    @property
    def origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]
