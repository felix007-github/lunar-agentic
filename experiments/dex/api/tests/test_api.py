import asyncio

import httpx

from dex_api.app import app


def get(path):
    async def request():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client:
            return await client.get(path)

    return asyncio.run(request())


def test_health_contract():
    response = get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "dex-lab-api"}


def test_initial_release_is_read_only_on_base():
    response = get("/api/config")
    assert response.status_code == 200
    assert response.json()["chain_id"] == 8453
    assert response.json()["trading_enabled"] is False
