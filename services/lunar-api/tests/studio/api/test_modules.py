"""Compose the real document and Studio resources without nested FastAPI apps."""

import json
from contextlib import asynccontextmanager
from copy import deepcopy
from pathlib import Path

import httpx
from fastapi import FastAPI
from lunar_ai.client import AIClient
from lunar_ai.services.studio.gateway.provider import GatewayProvider

from lunar_api.api.documents import register_routes as install_documents
from lunar_api.api.studio import register_routes as install_studio
from lunar_api.api.studio.errors import register_exception_handlers
from lunar_api.runtime.documents.resources import resources as document_resources
from lunar_api.runtime.studio.config import Settings
from lunar_api.runtime.studio.resources import resources as studio_resources
from tests.database import TestClient, database_for
from tests.studio.fakes import StreamingModel


def test_local_document_chat_proposal_and_restart(tmp_path):
    database = database_for(tmp_path)
    settings = Settings(_env_file=None, data_dir=tmp_path / "studio")
    model = StreamingModel(
        json.dumps(
            {"kind": "replace_selection", "replacementText": "Gamma", "summary": "Change Beta"}
        )
    )

    def application():
        @asynccontextmanager
        async def lifespan(app):
            # Every HTTP request here would mean a remaining internal service hop.
            def forbidden(request):
                raise AssertionError("Document chat and run projection must stay in process")

            async with (
                httpx.AsyncClient(transport=httpx.MockTransport(forbidden)) as http,
                document_resources(tmp_path / "documents", database=database) as documents,
                studio_resources(
                    settings,
                    documents,
                    provider=GatewayProvider(model),
                    database=database,
                    ai_client=AIClient("http://ai.test", "test-token", client=http),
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
        local = client.get("/api/ai-editor/runs/" + run).json()
        assert local["status"] == "completed"
        assert local["artifacts"][0]["metadata"]["appliedTo"] == "editor"
        assert len(model.requests) == 1
    with TestClient(application()) as client:
        history = client.get(endpoint + "/messages").json()
        assert history["runId"] == run
        assert any(message["status"] == "accepted" for message in history["items"])
        assert client.get("/api/ai-editor/runs/" + run).json()["status"] == "completed"
        source = client.get("/api/files/" + uploads[1]["file_id"] + "/download")
        assert b"Beta" in source.content and b"Gamma" not in source.content
