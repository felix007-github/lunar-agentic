"""Compose the real document and Studio resources without nested FastAPI apps."""

import json
from contextlib import asynccontextmanager
from copy import deepcopy
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from lunar_api.documents.module import install as install_documents
from lunar_api.documents.module import resources as document_resources
from lunar_api.studio.api.handlers import register_exception_handlers
from lunar_api.studio.core.config import Settings
from lunar_api.studio.module import install as install_studio
from lunar_api.studio.module import resources as studio_resources
from lunar_api.studio.services.execution import deliver_runs
from lunar_api.studio.services.gateway.provider import GatewayProvider
from tests.studio.fakes import StreamingModel


def test_local_document_chat_proposal_outbox_and_restart(tmp_path):
    settings = Settings(_env_file=None, data_dir=tmp_path / "studio")
    model = StreamingModel(
        json.dumps(
            {"kind": "replace_selection", "replacementText": "Gamma", "summary": "Change Beta"}
        )
    )
    received = []

    async def sink(snapshot):
        received.append(snapshot)

    def application():
        @asynccontextmanager
        async def lifespan(app):
            # Every HTTP request here would mean a remaining internal service hop.
            def forbidden(request):
                raise AssertionError("Document chat and run projection must stay in process")

            async with (
                httpx.AsyncClient(transport=httpx.MockTransport(forbidden)) as http,
                document_resources(tmp_path / "documents") as documents,
                studio_resources(
                    settings, documents, http, provider=GatewayProvider(model)
                ) as studio,
            ):
                app.state.documents, app.state.studio = documents, studio
                yield

        app = FastAPI(lifespan=lifespan)
        register_exception_handlers(app)
        install_documents(app)
        install_studio(app)
        return app

    with TestClient(application()) as client:
        uploads = client.post(
            "/api/files",
            files=[
                ("files", ("source.pdf", b"%PDF-1.4 fixture", "application/pdf")),
                ("files", ("source.html", b"<html><body>Beta</body></html>", "text/html")),
            ],
        ).json()["files"]
        document = client.post(
            "/api/review-cases",
            json={
                "pdf_file_id": uploads[0]["file_id"],
                "html_file_id": uploads[1]["file_id"],
            },
        ).json()["review_case_id"]
        body = deepcopy(
            json.loads((Path(__file__).parents[1] / "fixtures/edit-v1.json").read_text("utf-8"))[
                "createRequest"
            ]
        )
        body["documentId"] = document
        endpoint = f"/api/ai-editor/documents/{document}"
        begin = client.put(endpoint + "/turns/turn", json={"instruction": body["instruction"]})
        assert begin.status_code == 200
        result = client.post("/api/ai-editor/chat", json=body, headers={"x-chat-turn-id": "turn"})
        assert result.status_code == 200 and result.json()["kind"] == "proposal"
        run = result.headers["X-Agent-Run-Id"]
        proposal = result.json()["proposal"]["proposalId"]
        assert client.get("/api/ai-editor/runs/" + run).json()["status"] == "waiting_for_user"
        accepted = client.post(
            endpoint + "/turns/turn/outcome", json={"outcome": "accepted", "proposalId": proposal}
        )
        assert accepted.status_code == 200
        original = client.app.state.studio.runs.pending()

        async def broken(_snapshot):
            raise OSError("Controlled local projection failure")

        client.portal.call(deliver_runs, client.app.state.studio.runs, broken)
        assert client.app.state.studio.runs.pending() == original
        client.portal.call(deliver_runs, client.app.state.studio.runs, sink)
        assert not client.app.state.studio.runs.pending()
        assert received[-1]["status"] == "completed"
        assert received[-1]["artifacts"][0]["metadata"]["appliedTo"] == "editor"
        assert len(model.requests) == 1
    with TestClient(application()) as client:
        history = client.get(endpoint + "/messages").json()
        assert history["runId"] == run
        assert any(message["status"] == "accepted" for message in history["items"])
        assert client.get("/api/ai-editor/runs/" + run).json()["status"] == "completed"
        source = client.get("/api/files/" + uploads[1]["file_id"] + "/download")
        assert b"Beta" in source.content and b"Gamma" not in source.content
