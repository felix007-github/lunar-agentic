"""Keep conversation inspection after removing the improvement subsystem."""

import copy
import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient
from jsonschema import validate

from lunar_api.app import create_app
from lunar_api.config import Settings


def settings(directory):
    return Settings(data_dir=directory, environ={}, env_file=None, legacy=False)


def execution(identifier, conversation):
    return {
        "id": identifier,
        "createdAt": "2026-11-27T01:00:00Z",
        "conversationId": conversation,
        "task": {"title": "实际检索", "question": "保存的原问题"},
        "kind": "search",
        "skillId": "legal-v1",
        "model": {"model": "saved-model"},
        "text": "保存的原回答",
        "traceCoverage": "partial",
        "execution": {"engine": "langgraph", "graph": "legal-search/v1", "version": "1.2.22"},
        "trace": [
            {
                "id": "search",
                "kind": "search_documents",
                "name": "检索资料",
                "status": "error",
                "durationMs": 12,
                "input": {"query": "原检索词"},
                "output": {"error": "保存的失败原因"},
            }
        ],
        "summary": {"text": "保存的原回答"},
        "sources": [],
        "evaluation": {"checks": [{"label": "范围检查", "passed": False}]},
    }


def test_flows_keep_all_saved_steps_without_models_or_rsi(tmp_path, monkeypatch):
    async def forbidden(*_args, **_kwargs):
        raise AssertionError("Viewing flows must not call HTTP or models")

    monkeypatch.setattr(httpx.AsyncClient, "request", forbidden)
    monkeypatch.setattr(httpx.AsyncClient, "post", forbidden)
    app = create_app(settings(tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        repository = app.state.search.repository
        conversation = repository.create_conversation()
        saved = execution("request-0", conversation["id"])
        expected = copy.deepcopy(saved)
        for index in range(8):
            repository.save_execution(execution(f"request-{index}", conversation["id"]), "public")
        repository.save_execution(execution("internal", conversation["id"]), "evaluation")
        state = client.get("/api/flows/state").json()
        assert any(item["id"] == conversation["id"] for item in state["business"]["conversations"])
        assert len(client.get("/api/flows/records").json()["cases"]) == 8
        detail = client.get("/api/flows/records/request-0").json()
        assert detail["turns"][0]["steps"] == expected["trace"]
        assert detail["turns"][0]["execution"] == expected["execution"]
        assert detail["turns"][0]["coverage"] == "partial"
        assert detail["messages"][1]["content"] == expected["text"]
        assert detail["collection"]["category"] == "problem"
        assert client.get("/api/flows/records/internal").status_code == 404
        assert client.get("/api/flows/records/missing").status_code == 404
        assert client.post("/api/flows/records", json={}).status_code == 405
        assert client.get("/api/rsi/legal").status_code == 404
        assert not (tmp_path / "loop").exists()

    with TestClient(create_app(settings(tmp_path)), base_url="http://127.0.0.1:8000") as client:
        assert len(client.get("/api/flows/records").json()["cases"]) == 8
        assert client.get("/api/flows/records/request-0").json()["turns"] == detail["turns"]


def test_run_view_keeps_application_namespaces_and_contract(tmp_path):
    app = create_app(settings(tmp_path))
    with TestClient(app, base_url="http://127.0.0.1:8000") as client:
        repository = app.state.search.repository
        repository.save_execution(execution("same-id", "chat"), "public")
        studio = app.state.studio.runs
        original_list, original_get = studio.list, studio.get
        fixture_root = Path(__file__).resolve().parents[3] / "contracts/agent-run-v1"
        snapshot = json.loads(
            (fixture_root / "fixtures/summary-waiting.json").read_text(encoding="utf-8")
        )
        snapshot["id"] = "same-id"
        studio.list = lambda: [copy.deepcopy(snapshot)]
        studio.get = lambda identifier: copy.deepcopy(snapshot) if identifier == "same-id" else None
        try:
            items = client.get("/api/flows/runs").json()["items"]
            assert {item["application"] for item in items} == {"studio", "legal-search"}
            schema = json.loads((fixture_root / "run.schema.json").read_text(encoding="utf-8"))
            for item in items:
                validate(item, schema)
            for application in ("studio", "legal-search"):
                assert (
                    len(
                        client.get("/api/flows/runs", params={"application": application}).json()[
                            "items"
                        ]
                    )
                    == 1
                )
                detail = client.get("/api/flows/runs/same-id", params={"application": application})
                assert detail.json()["application"] == application
            assert client.get("/api/flows/runs?application=unknown").status_code == 400
            assert client.get("/api/flows/runs/same-id").status_code == 422
            assert client.get("/api/flows/runs/missing?application=legal-search").status_code == 404
        finally:
            studio.list, studio.get = original_list, original_get
