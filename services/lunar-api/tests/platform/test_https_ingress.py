import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from lunar_api.api.http import configure_http
from lunar_api.app import server
from lunar_api.config import Settings


@pytest.mark.parametrize(
    ("configured", "canonical"),
    [
        ("https://Lunar.Intra:443/", "https://lunar.intra"),
        ("https://lunar.intra:8443", "https://lunar.intra:8443"),
    ],
)
def test_public_https_origin_selects_production_defaults(configured, canonical):
    settings = Settings(env_file=None, environ={"LUNAR_PUBLIC_ORIGIN": configured})
    assert settings.public_origin == canonical
    assert settings.origins == [canonical]
    assert settings.auth_cookie_secure
    assert not settings.auth_registration_enabled
    assert not settings.auth_local_admin


@pytest.mark.parametrize(
    "origin",
    [
        "http://lunar.intra",
        "https://lunar.intra/api",
        "https://lunar.intra?",
        "https://user@lunar.intra",
        "https://lunar.intra:0",
        "https://lunar.intra:65536",
        "https://lunar.intra,https://other.intra",
        "https://*.intra",
    ],
)
def test_invalid_public_origin_is_rejected(origin):
    with pytest.raises(ValueError, match="LUNAR_PUBLIC_ORIGIN"):
        Settings(env_file=None, environ={"LUNAR_PUBLIC_ORIGIN": origin})


@pytest.mark.parametrize("unsafe", [{"AUTH_COOKIE_SECURE": "false"}, {"AUTH_LOCAL_ADMIN": "true"}])
def test_production_rejects_local_auth_configuration(unsafe):
    with pytest.raises(ValueError, match="LUNAR_PUBLIC_ORIGIN"):
        Settings(env_file=None, environ={"LUNAR_PUBLIC_ORIGIN": "https://lunar.intra", **unsafe})


def test_production_accepts_https_only_from_the_loopback_proxy(monkeypatch):
    server_options = {}
    monkeypatch.setattr(
        server.uvicorn, "run", lambda _app, **options: server_options.update(options)
    )
    server.run_server(host="127.0.0.1", port=8000, reload=False, postgres_configured=True)
    assert server_options["workers"] == 1
    assert server_options["proxy_headers"] is True
    assert server_options["forwarded_allow_ips"] == "127.0.0.1"

    origin = "https://lunar.intra:8443"
    app = FastAPI()
    configure_http(app, origins=[origin], public_origin=origin)

    @app.get("/health")
    @app.get("/api/probe")
    @app.post("/api/probe")
    async def ok():
        return {"ok": True}

    proxy_app = ProxyHeadersMiddleware(app, trusted_hosts=server_options["forwarded_allow_ips"])
    headers = {"Origin": origin, "X-Forwarded-Proto": "https"}
    upstream = "http://lunar.intra:8443"
    with TestClient(proxy_app, base_url=upstream, client=("127.0.0.1", 53001)) as client:
        assert client.post("/api/probe", headers=headers).status_code == 200
        assert client.post("/api/probe", headers={"Origin": origin}).status_code == 403
        assert (
            client.post("/api/probe", headers={**headers, "Host": "other.intra"}).status_code == 403
        )
        assert (
            client.post(
                "/api/probe", headers={**headers, "Origin": "http://localhost:5100"}
            ).status_code
            == 403
        )
        assert client.get("http://127.0.0.1:8000/health").status_code == 200
        assert client.get("http://127.0.0.1:8000/api/probe").status_code == 403

    with TestClient(proxy_app, base_url=upstream, client=("192.0.2.10", 53001)) as client:
        assert client.post("/api/probe", headers=headers).status_code == 403
