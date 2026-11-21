"""Read-only foundation. Wallet signing stays in the user's browser."""

from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(title="DEX Lab API", version="0.1.0")


class HealthResponse(BaseModel):
    status: str
    service: str


class ConfigResponse(BaseModel):
    chain_id: int
    chain_name: str
    native_symbol: str
    trading_enabled: bool


@app.get("/api/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok", service="dex-lab-api")


@app.get("/api/config", response_model=ConfigResponse)
def config() -> ConfigResponse:
    return ConfigResponse(
        chain_id=8453,
        chain_name="Base",
        native_symbol="ETH",
        trading_enabled=False,
    )
