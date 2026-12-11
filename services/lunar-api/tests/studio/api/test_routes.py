from lunar_api.common.limits import RequestSizeLimit
from lunar_api.runtime.studio.config import Settings
from tests.database import TestClient
from tests.factories import studio_app as create_app
from tests.studio.unit.test_retrieval import service


def test_disabled_health_configuration_and_migration_boundary(tmp_path, contract):
    unused = tmp_path / "unused"
    app = create_app(
        Settings(_env_file=None, ai_provider="none", retrieval_provider="none", data_dir=unused)
    )
    with TestClient(app) as client:
        health = client.get("/health").json()
        assert health["service"] == "lunar-agent-orchestrator"
        assert health["retrieval"] == "unconfigured" and health["chatAvailable"] is False
        unavailable = client.post("/api/ai-editor/retrieval/index", json=contract["indexRequest"])
        assert unavailable.status_code == 503
        assert unavailable.json()["error"]["code"] == "retrieval-unavailable"
        for path in ("/chat", "/retrieval/index/start"):
            response = client.post("/api/ai-editor" + path, json={})
            assert response.status_code == 400
    assert not (unused / "run-store").exists()
    assert not (unused / "retrieval.db").exists()


def test_real_workflow_through_http_and_cors(tmp_path, contract):
    settings = Settings(_env_file=None, retrieval_provider="none")
    with TestClient(create_app(settings, service(tmp_path))) as client:
        response = client.post("/api/ai-editor/retrieval/index", json=contract["indexRequest"])
        assert response.status_code == 200
        assert response.json()["indexId"] == contract["expectedIndexId"]
        assert "index_id" not in response.json()
        response = client.post("/api/ai-editor/retrieval/search", json=contract["searchRequest"])
        assert response.status_code == 200
        assert response.json()["hits"][0]["chunkId"] == "retrieval-chunk-2"
        assert all(None not in hit.values() for hit in response.json()["hits"])
        body = {**contract["searchRequest"], "baseVersion": {"generation": 1, "revision": 8}}
        assert client.post("/api/ai-editor/retrieval/search", json=body).status_code == 409
        preflight = client.options(
            "/api/ai-editor/retrieval/index",
            headers={
                "Origin": "http://localhost:5100",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers["access-control-allow-origin"] == "http://localhost:5100"
        denied = client.options(
            "/api/ai-editor/retrieval/index",
            headers={
                "Origin": "http://untrusted.test",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert "access-control-allow-origin" not in denied.headers


def test_invalid_payload_has_bounded_errors_without_echoing_document(contract):
    settings = Settings(_env_file=None, retrieval_provider="none")
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/ai-editor/retrieval/index",
            json={
                **contract["indexRequest"],
                "html": "private document text",
            },
        )
        assert response.status_code == 400
        assert "private document text" not in response.text
        assert response.json()["error"]["code"] == "invalid-retrieval-request"


def test_body_limit_checks_declared_and_streamed_bytes():
    app = create_app(Settings(_env_file=None, retrieval_provider="none"))
    app.add_middleware(RequestSizeLimit, max_bytes=20)
    with TestClient(app) as client:
        response = client.post(
            "/api/ai-editor/retrieval/index", content="{}", headers={"content-length": "21"}
        )
        assert response.status_code == 413
        response = client.post(
            "/api/ai-editor/retrieval/index",
            content=iter([b"a" * 10, b"b" * 11]),
            headers={"content-type": "application/json"},
        )
        assert response.status_code == 413


def test_batch_upload_routes_and_finished_progress_stream(tmp_path, contract):
    settings = Settings(_env_file=None, retrieval_provider="none", ai_provider="none")
    retrieval = service(tmp_path)
    with TestClient(create_app(settings, retrieval)) as client:
        body = contract["indexRequest"]
        identity = {key: value for key, value in body.items() if key != "chunks"}
        response = client.post(
            "/api/ai-editor/retrieval/index/start", json={**identity, "totalChunks": 3}
        )
        assert response.status_code == 200
        root = "/api/ai-editor/retrieval/index/" + response.json()["uploadId"]
        response = client.post(
            root + "/batch",
            json={
                "protocolVersion": identity["protocolVersion"],
                "sequence": 0,
                "chunks": body["chunks"],
            },
        )
        assert response.status_code == 200 and response.json()["receivedChunks"] == 3
        for _ in range(2):
            response = client.post(
                root + "/commit", json={"protocolVersion": identity["protocolVersion"]}
            )
            assert (
                response.status_code == 200
                and response.json()["indexId"] == contract["expectedIndexId"]
            )
        assert retrieval.embeddings.calls == 1
        response = client.get(root + "/events", headers={"origin": "http://localhost:5100"})
        assert '"phase":"complete"' in response.text
        assert response.headers["access-control-allow-origin"] == "http://localhost:5100"
