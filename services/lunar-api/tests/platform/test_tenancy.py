"""Every business adapter is selected by the authenticated storage identity."""

import asyncio
import json
import re
from contextlib import closing
from uuid import uuid4

import httpx
import psycopg
import pytest
from lunar_ai.client import AIClient
from lunar_ai.identity import describe as describe_ai_identity
from lunar_ai.services.studio.retrieval import content_digest, index_id
from psycopg import sql
from psycopg_pool import PoolClosed

from lunar_api.config import Settings
from lunar_api.repositories.search.repository import Repository
from lunar_api.repositories.studio.retrieval import RetrievalStorage
from lunar_api.repositories.studio.runs import RunStore
from lunar_api.runtime.tenancy import TenantApplications, user_settings
from lunar_api.schemas.studio.retrieval import IndexRequest
from tests.database import Store, database_for


@pytest.fixture
def anyio_backend():
    return "asyncio", {"loop_factory": asyncio.SelectorEventLoop}


@pytest.fixture
def tenant_environment(tmp_path):
    database = database_for(tmp_path / "global-database")
    settings = Settings(data_dir=tmp_path, env_file=None, environ={})
    users = [
        {"id": uuid4().hex, "storagePrefix": database.schema_prefix},
        {"id": uuid4().hex, "storagePrefix": "user_" + uuid4().hex[:24]},
    ]
    yield settings, database, users
    prefix = users[1]["storagePrefix"]
    assert re.fullmatch(r"user_[0-9a-f]{24}", prefix)
    with psycopg.connect(database.dsn, autocommit=True) as connection:
        schemas = connection.execute(
            "SELECT nspname FROM pg_namespace WHERE left(nspname,%s)=%s",
            (len(prefix) + 1, prefix + "_"),
        ).fetchall()
        for (name,) in schemas:
            connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(name)))


def client_for(manager, user):
    async def dispatch(scope, receive, send):
        await manager.dispatch(scope, user, receive, send)

    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=dispatch),
        base_url="http://127.0.0.1:8000",
        headers={"Origin": "http://127.0.0.1:5100"},
    )


@pytest.mark.anyio
async def test_existing_data_belongs_only_to_original_user_and_resources_stay_isolated(
    tenant_environment,
):
    settings, database, (original, newcomer) = tenant_environment
    store = Store(settings.paths["documents"], database=database)
    pdf, _ = store.save_file("original.pdf", "application/pdf", b"%PDF-1.4 original owner")
    html, _ = store.save_file("original.html", "text/html", b"<p>Original private document</p>")
    case = store.create_review_case(pdf["id"], html["id"])
    conversation = Repository(database).create_conversation()
    run_id = RunStore(database).begin_turn(case["id"], "original-turn", "Original private task")
    manager = TenantApplications(settings, database)
    async with manager.lifespan():
        async with client_for(manager, original) as owner, client_for(manager, newcomer) as other:
            owned_cases, empty_cases = await asyncio.gather(
                owner.get("/api/review-cases"), other.get("/api/review-cases")
            )
            assert owned_cases.json()["total"] == 1
            assert empty_cases.json()["total"] == 0
            assert (await owner.get(f"/api/files/{html['id']}/download")).status_code == 200
            for route in (
                f"/api/files/{html['id']}/download",
                f"/api/review-cases/{case['id']}",
                f"/api/legal/conversations/{conversation['id']}",
                f"/api/ai-editor/runs/{run_id}",
            ):
                assert (await other.get(route)).status_code == 404, route
            assert (
                await owner.get(f"/api/legal/conversations/{conversation['id']}")
            ).status_code == 200
            assert (await owner.get(f"/api/ai-editor/runs/{run_id}")).status_code == 200
            another_chat = (await other.post("/api/legal/conversations", json={})).json()
            assert another_chat["id"] != conversation["id"]
            assert (
                await owner.get(f"/api/legal/conversations/{another_chat['id']}")
            ).status_code == 404

        first_app = await manager.application_for(original)
        second_app = await manager.application_for(newcomer)
        assert first_app is await manager.application_for(original)
        assert first_app.state.documents.store.database is database
        other_database = second_app.state.database
        assert other_database.schema_prefix == newcomer["storagePrefix"]
        assert first_app.state.documents.store.files_dir == settings.paths["documents"] / "files"
        assert second_app.state.documents.store.files_dir == (
            settings.data_dir / "users" / newcomer["id"] / "documents" / "files"
        )
        assert first_app.state.search.model_capacity is second_app.state.search.model_capacity
        assert first_app.state.search.locks is not second_app.state.search.locks
        assert first_app.state.studio.uploads is not second_app.state.studio.uploads
        first_cache = RetrievalStorage(database)
        second_cache = RetrievalStorage(other_database)
        first_cache.publish(
            "same-owner", "same-index", "original", "original-storage", 1, "ns", None
        )
        second_cache.publish("same-owner", "same-index", "new-user", "new-storage", 1, "ns", None)
        assert first_cache.active_storage_id("same-owner") == "original-storage"
        assert second_cache.active_storage_id("same-owner") == "new-storage"
        first_cache.put_embeddings("same-namespace", {"same-hash": [1.0, 0.0]})
        second_cache.put_embeddings("same-namespace", {"same-hash": [0.0, 1.0]})
        assert first_cache.get_embeddings("same-namespace", ["same-hash"]) == {
            "same-hash": [1.0, 0.0]
        }
        assert second_cache.get_embeddings("same-namespace", ["same-hash"]) == {
            "same-hash": [0.0, 1.0]
        }
    with pytest.raises(PoolClosed):
        other_database.connect("documents")
    with closing(database.connect("documents")) as connection:
        assert connection.execute("SELECT COUNT(*) FROM review_cases").fetchone()[0] == 1


@pytest.mark.anyio
async def test_same_user_parallel_first_requests_reuse_one_application(tenant_environment):
    settings, database, (_original, newcomer) = tenant_environment
    manager = TenantApplications(settings, database)
    async with manager.lifespan():
        first, second = await asyncio.gather(
            manager.application_for(newcomer), manager.application_for(newcomer)
        )
        assert first is second
        assert len(manager._applications) == 1


@pytest.mark.anyio
async def test_foreign_mutations_and_identical_file_content_remain_private(tenant_environment):
    settings, database, (original, newcomer) = tenant_environment
    # Exercise resource isolation after passing the independent document grant check.
    original["documentPermission"] = newcomer["documentPermission"] = "edit"
    manager = TenantApplications(settings, database)
    async with manager.lifespan():
        owner_app = await manager.application_for(original)
        other_app = await manager.application_for(newcomer)
        content = b"<p>Same bytes uploaded independently by two users.</p>"
        pdf = b"%PDF-1.4 independently uploaded content"
        cases = []
        for app, name in ((owner_app, "owner"), (other_app, "other")):
            store = app.state.documents.store
            pdf_file, _ = store.save_file(name + ".pdf", "application/pdf", pdf)
            html_file, _ = store.save_file(name + ".html", "text/html", content)
            cases.append(store.create_review_case(pdf_file["id"], html_file["id"]))
        assert cases[0]["html_file_id"] == cases[1]["html_file_id"]
        conversation = owner_app.state.search.repository.create_conversation()
        async with client_for(manager, original) as owner, client_for(manager, newcomer) as other:
            foreign_case = "/api/review-cases/" + cases[0]["id"]
            foreign_chat = "/api/legal/conversations/" + conversation["id"]
            for response in (
                await other.put(
                    foreign_case + "/html",
                    json={
                        "html": "<p>Replacement</p>",
                        "expected_version": cases[0]["html_version"],
                    },
                ),
                await other.delete(foreign_case),
                await other.patch(foreign_chat, json={"title": "Changed by another user"}),
                await other.delete(foreign_chat),
            ):
                assert response.status_code == 404
            assert (await owner.get(foreign_chat)).json()["title"] == conversation["title"]
            assert (await other.delete("/api/review-cases/" + cases[1]["id"])).status_code == 204
            download = await owner.get(f"/api/files/{cases[0]['html_file_id']}/download")
            assert download.status_code == 200
            assert download.content == content
            assert (await owner.get(foreign_case)).json()["html_filename"] == "owner.html"
            assert (
                await other.get(f"/api/files/{cases[0]['html_file_id']}/download")
            ).status_code == 404


@pytest.mark.anyio
async def test_staged_upload_identifiers_and_qdrant_adapters_are_private(tenant_environment):
    settings, database, (original, newcomer) = tenant_environment
    settings.studio_config.update(
        RETRIEVAL_PROVIDER="qdrant",
        AI_EMBEDDING_ENDPOINT="http://embeddings.invalid/v1",
        AI_EMBEDDING_API_KEY="test-only",
    )
    manager = TenantApplications(settings, database)
    body = {
        "protocolVersion": "lunar-ai-retrieval/v1",
        "conversationId": "same-conversation-id",
        "documentId": "same-document-id",
        "baseVersion": {"generation": 1, "revision": 1},
        "totalChunks": 1,
    }
    batch = {
        "protocolVersion": "lunar-ai-retrieval/v1",
        "sequence": 0,
        "chunks": [{"chunkId": "private-chunk", "tagName": "p", "text": "Owner only"}],
    }
    async with manager.lifespan():
        async with client_for(manager, original) as owner, client_for(manager, newcomer) as other:
            started = await owner.post("/api/ai-editor/retrieval/index/start", json=body)
            assert started.status_code == 200
            upload_id = started.json()["uploadId"]
            route = "/api/ai-editor/retrieval/index/" + upload_id
            assert (await other.post(route + "/batch", json=batch)).status_code == 404
            assert (
                await other.post(
                    route + "/commit", json={"protocolVersion": "lunar-ai-retrieval/v1"}
                )
            ).status_code == 404
            events = await other.get(route + "/events")
            data = next(line[6:] for line in events.text.splitlines() if line.startswith("data: "))
            assert json.loads(data)["status"] == 404
            assert "Owner only" not in events.text
            assert (await owner.post(route + "/batch", json=batch)).json()["receivedChunks"] == 1
            own_start = await other.post("/api/ai-editor/retrieval/index/start", json=body)
            assert own_start.json()["uploadId"] != upload_id
        owner_app = await manager.application_for(original)
        other_app = await manager.application_for(newcomer)
        first = owner_app.state.studio.retrieval
        second = other_app.state.studio.retrieval
        assert first.scope != second.scope
        assert newcomer["id"] in second.scope
        assert first.storage.database is database
        assert second.storage.database is other_app.state.database

        ai_token = "private-internal-fixture-token"
        identity_descriptor = describe_ai_identity("studio", {}, "0" * 64, ai_token)
        sent = []

        def ai_handler(request):
            value = json.loads(request.content)
            sent.append(value)
            if value["operation"] == "system.identity":
                assert value["payload"] == {"role": "studio"}
                return httpx.Response(200, json={"result": identity_descriptor})
            if value["operation"] == "retrieval.describe":
                return httpx.Response(200, json={"result": {"namespace": "fixture-model"}})
            assert value["operation"] == "retrieval.stage"
            indexed = IndexRequest.model_validate(value["payload"]["request"])
            return httpx.Response(
                200,
                json={
                    "result": {
                        "namespace": "fixture-model",
                        "storageId": uuid4().hex,
                        "contentDigest": content_digest(indexed),
                    }
                },
            )

        indexed = IndexRequest.model_validate(
            {
                key: value
                for key, value in {**body, "chunks": batch["chunks"]}.items()
                if key != "totalChunks"
            }
        )
        async with httpx.AsyncClient(transport=httpx.MockTransport(ai_handler)) as http:
            remote = AIClient("http://ai.invalid", ai_token, client=http)
            first.client = second.client = remote
            await first.index(indexed)
            await second.index(indexed)
        staged = [value["payload"] for value in sent if value["operation"] == "retrieval.stage"]
        assert [payload["scope"] for payload in staged] == [first.scope, second.scope]
        assert staged[0]["request"] == staged[1]["request"]
        identity = index_id(indexed)
        assert (
            first.storage.publication(identity)["storage_id"]
            != second.storage.publication(identity)["storage_id"]
        )


@pytest.mark.anyio
async def test_private_citations_and_identical_chat_request_ids_do_not_cross_users(
    tenant_environment,
):
    settings, database, (original, newcomer) = tenant_environment
    manager = TenantApplications(settings, database)
    async with manager.lifespan():
        async with client_for(manager, original) as owner, client_for(manager, newcomer) as other:
            uploaded = await owner.post(
                "/api/citations/documents",
                files={"file": ("private.html", b"<p>Owner-only citation text.</p>", "text/html")},
            )
            assert uploaded.status_code == 201
            document = uploaded.json()["id"]
            assert (await owner.get(f"/api/citations/documents/{document}")).status_code == 200
            assert (await other.get(f"/api/citations/documents/{document}")).status_code == 404
            assert (
                await other.get(f"/api/citations/documents/{document}/export")
            ).status_code == 404
            relinked = await other.post(
                f"/api/citations/documents/{document}/conversation", json={}
            )
            assert relinked.status_code == 404
            request_id = str(uuid4())
            route = f"/api/legal/chat/requests/{request_id}"
            for user, reader, alternate, answer in (
                (original, owner, other, "Owner-only conversation"),
                (newcomer, other, owner, "Other user's conversation"),
            ):
                app = await manager.application_for(user)
                repository = app.state.search.repository
                conversation_id = repository.create_conversation()["id"]
                repository.begin_turn(conversation_id, "Private question", request_id)
                repository.finish_turn(
                    conversation_id,
                    {
                        "id": request_id,
                        "text": answer,
                        "summary": {},
                        "sources": [],
                        "kind": "reply",
                    },
                )
                own = await reader.get(route)
                assert own.status_code == 200
                assert own.json()["messages"][-1]["content"] == answer
                foreign = await alternate.get(route)
                if foreign.status_code == 200:
                    assert foreign.json()["messages"][-1]["content"] != answer
                else:
                    assert foreign.status_code == 404


def test_user_paths_and_qdrant_collection_are_derived_from_server_identity(tenant_environment):
    settings, database, (original, newcomer) = tenant_environment
    settings.studio_config["QDRANT_COLLECTION"] = "existing-private-collection"
    assert user_settings(settings, database, original).paths == settings.paths
    derived = user_settings(settings, database, newcomer)
    assert derived.studio.qdrant_collection == "existing-private-collection__user_" + newcomer["id"]
    assert settings.studio.qdrant_collection == "existing-private-collection"
    with pytest.raises(ValueError, match="identity"):
        user_settings(
            settings, database, {"id": "../../outside", "storagePrefix": database.schema_prefix}
        )
    with pytest.raises(ValueError, match="namespace"):
        user_settings(settings, database, {**newcomer, "storagePrefix": "another-workspace"})


@pytest.mark.anyio
async def test_tenant_manager_never_reuses_injected_storage_across_users(tenant_environment):
    settings, database, (_original, newcomer) = tenant_environment
    original_store = Store(settings.paths["documents"], database=database)
    manager = TenantApplications(
        settings,
        database,
        overrides={"documents_store": original_store},
    )
    async with manager.lifespan():
        app = await manager.application_for(newcomer)
        assert app.state.documents.store is not original_store
        assert app.state.documents.store.database is not database
