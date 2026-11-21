import hashlib
import json
from pathlib import Path
from typing import Literal, Self

from pydantic import Field, HttpUrl, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    host: str = "127.0.0.1"
    port: int = Field(default=8001, ge=1, le=65535)
    cors_origins: str = "http://localhost:5100,http://127.0.0.1:5100"
    data_dir: Path = Path("data")
    ai_provider: Literal["none", "gateway"] = "none"
    ai_gateway_endpoint: HttpUrl | None = None
    ai_gateway_tenant_key: SecretStr | None = None
    ai_model: str | None = None
    ai_timeout_ms: int = Field(default=60000, ge=1000, le=600000)
    ai_max_retries: int = Field(default=2, ge=0, le=5)
    evaluation_models: str = ""
    evaluation_model_revision: str = Field(default="unspecified", min_length=1, max_length=200)
    retrieval_provider: Literal["none", "qdrant"] = "none"
    ai_embedding_provider: Literal["openai-compatible", "model-serving"] = "openai-compatible"
    ai_embedding_endpoint: HttpUrl | None = None
    ai_embedding_api_key: SecretStr | None = None
    ai_embedding_model: str = Field(default="BAAI/bge-m3", min_length=1)
    ai_embedding_timeout_ms: int = Field(default=60000, ge=1000, le=600000)
    ai_embedding_max_retries: int = Field(default=2, ge=0, le=5)
    ai_embedding_batch_size: int = Field(default=64, ge=1, le=2048)
    ai_embedding_concurrency: int = Field(default=2, ge=1, le=16)
    ai_embedding_cache_version: str = Field(default="1", min_length=1)
    qdrant_url: HttpUrl = HttpUrl("http://127.0.0.1:16333")
    qdrant_api_key: SecretStr | None = None
    qdrant_collection: str = Field(
        default="lunar_orchestrator_chunks", min_length=1, max_length=255
    )
    qdrant_timeout_ms: int = Field(default=60000, ge=1000, le=600000)

    @model_validator(mode="after")
    def validate_retrieval(self) -> Self:
        if self.ai_provider == "gateway" and not (
            self.ai_gateway_endpoint
            and self.ai_gateway_tenant_key
            and self.ai_gateway_tenant_key.get_secret_value()
            and self.ai_model
        ):
            raise ValueError(
                "Gateway requires AI_GATEWAY_ENDPOINT, AI_GATEWAY_TENANT_KEY and AI_MODEL"
            )
        if self.retrieval_provider == "qdrant":
            if self.ai_embedding_endpoint is None:
                raise ValueError("AI_EMBEDDING_ENDPOINT is required for retrieval")
            if self.ai_embedding_provider == "openai-compatible" and (
                not self.ai_embedding_api_key or not self.ai_embedding_api_key.get_secret_value()
            ):
                raise ValueError("AI_EMBEDDING_API_KEY is required for openai-compatible")
        return self

    @property
    def origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def embedding_namespace(self) -> str:
        # A key rotation/tenant change cannot reuse another credential's cached vectors.
        credential = (
            self.ai_embedding_api_key.get_secret_value() if self.ai_embedding_api_key else ""
        )
        identity = [
            self.ai_embedding_provider,
            str(self.ai_embedding_endpoint).rstrip("/"),
            self.ai_embedding_model,
            self.ai_embedding_cache_version,
            hashlib.sha256(credential.encode()).hexdigest(),
        ]
        return hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
