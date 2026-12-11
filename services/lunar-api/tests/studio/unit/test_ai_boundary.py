"""Exercise the real internal HTTP boundary without a model or business database."""

import asyncio
import json
from collections import OrderedDict
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from lunar_ai.app import create_app
from lunar_ai.client import AIClient
from lunar_ai.config import Settings
from lunar_ai.runtime.studio.operations import respond_stream
from lunar_ai.runtime.studio.retrieval import DerivedCache

from lunar_api.common.studio.errors import ServiceError
from lunar_api.integrations.studio.provider import GatewayProvider
from lunar_api.integrations.studio.retrieval import RemoteRetrieval
from lunar_api.schemas.studio.retrieval import IndexRequest, SearchRequest

TOKEN = "studio-internal-test-credential-0001"
FIXTURES = Path(__file__).parents[1] / "fixtures"


class Model:
    def __init__(self):
        self.calls = []

    async def complete(self, messages, on_delta=None):
        self.calls.append(messages)
        if on_delta:
            await on_delta("Hello ")
            await on_delta("World")
        return "Hello World"


class Embeddings:
    async def embed(self, texts):
        return [[1, 0] for _ in texts]


class Vectors:
    def __init__(self):
        self.chunks = {}

    async def stage(self, identity, request, _vectors):
        self.chunks[identity] = request.chunks

    async def load(self, identity):
        return self.chunks[identity]

    async def search(self, identity, _vector, limit):
        return [chunk.chunk_id for chunk in self.chunks[identity]][:limit]


class Publications:
    def __init__(self):
        self.value = None

    def publication(self, identity):
        return deepcopy(self.value) if self.value and self.value["index_id"] == identity else None

    def active_storage_id(self, _owner):
        return self.value["storage_id"] if self.value else None

    def publish(self, owner, identity, digest, storage_id, count, namespace, expected):
        if self.active_storage_id(owner) != expected:
            raise ServiceError(409, "retrieval-publish-conflict", "Index changed.")
        self.value = {
            "owner_key": owner,
            "index_id": identity,
            "content_digest": digest,
            "storage_id": storage_id,
            "chunk_count": count,
            "namespace": namespace,
        }


def app(tmp_path, *, model=None, retrieval=False, extra=None):
    values = {"LUNAR_AI_TOKEN": TOKEN}
    if retrieval:
        values.update(
            {
                "STUDIO_RETRIEVAL_PROVIDER": "qdrant",
                "STUDIO_AI_EMBEDDING_ENDPOINT": "http://embeddings.test/v1",
                "STUDIO_AI_EMBEDDING_API_KEY": "test-only",
            }
        )
    values.update(extra or {})
    application = create_app(
        Settings(environ=values, env_file=tmp_path / "missing.env"),
        overrides={"models": {"studio": model or Model()}},
    )
    return application


def test_editing_and_streaming_cross_ai_http_boundary(tmp_path):
    async def scenario():
        model = Model()
        application = app(tmp_path, model=model)
        request = json.loads((FIXTURES / "provider-parity.json").read_text("utf-8"))[0]["request"]
        async with (
            application.router.lifespan_context(application),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=application), base_url="http://ai.test"
            ) as http,
        ):
            provider = GatewayProvider(AIClient("http://ai.test", TOKEN, client=http))
            plain = await provider.respond(request)
            events = []

            async def emit(name, value):
                events.append((name, value))

            streamed = await provider.respond(request, emit)
            assert plain == streamed == {"kind": "message", "message": "Hello World"}
            assert "".join(event[1]["delta"] for event in events) == "Hello World"
            assert all(event[0] == "message-delta" for event in events)
            assert len(model.calls) == 2
            assert model.calls[0][0]["role"] == "system"
            # Model instructions were built by lunar-ai, not by the API adapter.
            assert len(model.calls[0][0]["content"]) > 100

    asyncio.run(scenario())


def test_retrieval_roundtrip_preserves_publication_and_scope(tmp_path):
    async def scenario():
        application = app(tmp_path, retrieval=True)
        context = application.state.context
        vectors = Vectors()
        context.studio_embedding_cache = DerivedCache()
        context.studio_retrieval_cache = OrderedDict(
            {
                "lunar_orchestrator_chunks": (Embeddings(), vectors, OrderedDict()),
            }
        )
        fixture = json.loads((FIXTURES / "retrieval-v1.json").read_text("utf-8"))
        indexed = IndexRequest.model_validate(fixture["indexRequest"])
        query = SearchRequest.model_validate(fixture["searchRequest"])
        publications = Publications()
        async with (
            application.router.lifespan_context(application),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=application), base_url="http://ai.test"
            ) as http,
        ):
            client = AIClient("http://ai.test", TOKEN, client=http)
            service = RemoteRetrieval(publications, "lunar_orchestrator_chunks", client=client)
            result = await service.index(indexed)
            publication = deepcopy(publications.value)
            assert await service.index(indexed) == result
            assert len(vectors.chunks) == 1
            answer = await service.search(query)
            assert answer["indexId"] == result["indexId"]
            assert answer["hits"][0]["chunkId"] == "retrieval-chunk-2"
            assert publications.value == publication
            changed = indexed.model_copy(deep=True)
            changed.chunks[0].text += " different"
            with pytest.raises(ServiceError, match="different chunks"):
                await service.index(changed)
            foreign = RemoteRetrieval(publications, "other-tenant", client=client)
            with pytest.raises(ServiceError) as denied:
                await foreign.search(query)
            assert denied.value.status == 403
            assert publications.value == publication

    asyncio.run(scenario())


def test_api_rechecks_publication_after_remote_search(tmp_path):
    async def scenario():
        application = app(tmp_path, retrieval=True)
        context = application.state.context
        context.studio_embedding_cache = DerivedCache()
        context.studio_retrieval_cache = OrderedDict(
            {
                "lunar_orchestrator_chunks": (Embeddings(), Vectors(), OrderedDict()),
            }
        )
        fixture = json.loads((FIXTURES / "retrieval-v1.json").read_text("utf-8"))
        publications = Publications()
        async with (
            application.router.lifespan_context(application),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=application), base_url="http://ai.test"
            ) as http,
        ):
            client = AIClient("http://ai.test", TOKEN, client=http)
            service = RemoteRetrieval(publications, "lunar_orchestrator_chunks", client=client)
            await service.index(IndexRequest.model_validate(fixture["indexRequest"]))
            original = http._transport.handle_async_request

            async def concurrent_change(request):
                result = await original(request)
                if json.loads(request.content)["operation"] == "retrieval.search":
                    publications.value["storage_id"] = "0" * 32
                return result

            http._transport.handle_async_request = concurrent_change
            with pytest.raises(ServiceError) as stale:
                await service.search(SearchRequest.model_validate(fixture["searchRequest"]))
            assert stale.value.code == "retrieval-index-stale"

    asyncio.run(scenario())


def test_indexing_rejects_ai_configuration_change_before_staging(tmp_path):
    async def scenario():
        first = app(tmp_path / "first", retrieval=True)
        replacement = app(
            tmp_path / "replacement",
            retrieval=True,
            extra={"STUDIO_AI_EMBEDDING_MODEL": "replacement-model"},
        )
        staged = []

        async def forbidden_stage(_payload, _context):
            staged.append(True)
            raise AssertionError("A stale AI identity cannot build or publish an index.")

        replacement.state.operations["retrieval.stage"] = forbidden_stage
        transports = [httpx.ASGITransport(app=first), httpx.ASGITransport(app=replacement)]

        class RestartingAI(httpx.AsyncBaseTransport):
            active = 0

            async def handle_async_request(self, request):
                result = await transports[self.active].handle_async_request(request)
                if json.loads(request.content)["operation"] == "retrieval.describe":
                    self.active = 1
                return result

        fixture = json.loads((FIXTURES / "retrieval-v1.json").read_text("utf-8"))
        publications = Publications()
        async with (
            first.router.lifespan_context(first),
            replacement.router.lifespan_context(replacement),
            httpx.AsyncClient(transport=RestartingAI(), base_url="http://ai.test") as http,
        ):
            service = RemoteRetrieval(
                publications,
                "lunar_orchestrator_chunks",
                client=AIClient("http://ai.test", TOKEN, client=http),
            )
            with pytest.raises(ServiceError) as conflict:
                await service.index(IndexRequest.model_validate(fixture["indexRequest"]))
            assert conflict.value.status == 409
            assert conflict.value.code == "ai-identity-changed"
            assert staged == []
            assert publications.value is None

    asyncio.run(scenario())


def test_cancelled_stream_closes_ai_model_and_api_transport():
    async def scenario():
        closed = asyncio.Event()

        class SlowModel:
            async def complete(self, _messages, on_delta=None):
                try:
                    await on_delta("Partial")
                    await asyncio.Event().wait()
                finally:
                    closed.set()

        request = json.loads((FIXTURES / "provider-parity.json").read_text("utf-8"))[0]["request"]
        events = await respond_stream(
            {"request": request}, SimpleNamespace(model=lambda _: SlowModel())
        )
        assert (await anext(events))["type"] == "event"
        await events.aclose()
        assert closed.is_set()

        transport_closed = asyncio.Event()

        class StreamingClient:
            async def stream(self, _operation, _payload):
                try:
                    yield {"type": "event", "event": "message-delta", "data": {"delta": "x"}}
                    await asyncio.Event().wait()
                finally:
                    transport_closed.set()

        async def disconnected(_name, _data):
            raise asyncio.CancelledError

        with pytest.raises(asyncio.CancelledError):
            await GatewayProvider(StreamingClient()).respond(request, disconnected)
        assert transport_closed.is_set()

    asyncio.run(scenario())
