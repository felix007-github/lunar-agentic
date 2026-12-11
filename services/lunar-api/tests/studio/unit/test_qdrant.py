import asyncio
import json

import httpx
import pytest
from lunar_ai.integrations.studio.qdrant import QdrantVectorStore
from lunar_ai.runtime.studio.config import Settings

from lunar_api.common.studio.errors import ServiceError


def test_qdrant_stages_batches_without_deleting_then_loads_and_queries(index_request):
    async def scenario():
        calls, points = [], []

        def handler(request):
            body = json.loads(request.content) if request.content else None
            path = request.url.path
            calls.append((request.method, path, body))
            assert request.headers["api-key"] == "test-only"
            if request.method == "GET":
                return httpx.Response(404)
            if path.endswith("/points"):
                points.extend(body["points"])
            if path.endswith("/scroll"):
                if "offset" not in body:
                    return httpx.Response(
                        200,
                        json={"result": {"points": points[:2], "next_page_offset": "next-page"}},
                    )
                return httpx.Response(200, json={"result": {"points": points[2:]}})
            if path.endswith("/query"):
                assert body["filter"]["must"][0]["match"]["value"] == "staging"
                return httpx.Response(200, json={"result": {"points": [points[1]]}})
            return httpx.Response(200, json={"result": True})

        settings = Settings(_env_file=None, retrieval_provider="none", qdrant_api_key="test-only")
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            vectors = QdrantVectorStore(settings, client)
            await vectors.stage("staging", index_request, [[1, 0]] * 3)
            assert await vectors.load("staging") == index_request.chunks
            assert await vectors.search("staging", [0, 1], 2) == ["retrieval-chunk-2"]
        assert all(method != "DELETE" for method, _, _ in calls)
        assert all("lunar_orchestrator_chunks" in path for _, path, _ in calls)
        assert len({point["id"] for point in points}) == 3
        assert all(point["payload"]["storageId"] == "staging" for point in points)

    asyncio.run(scenario())


def test_qdrant_rejects_incompatible_model_before_writing(index_request):
    async def scenario():
        calls = []

        def handler(request):
            calls.append(request.method)
            return httpx.Response(
                200,
                json={
                    "result": {
                        "config": {"params": {"vectors": {"size": 1024, "distance": "Cosine"}}}
                    }
                },
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            store = QdrantVectorStore(Settings(_env_file=None, retrieval_provider="none"), client)
            with pytest.raises(ServiceError) as failure:
                await store.stage("staging", index_request, [[1, 0]] * 3)
            assert failure.value.code == "vector-dimensions-mismatch"
        assert calls == ["GET"]

    asyncio.run(scenario())


def test_qdrant_errors_do_not_expose_response_content():
    async def scenario():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(500, text="private provider details")
            )
        ) as client:
            store = QdrantVectorStore(Settings(_env_file=None, retrieval_provider="none"), client)
            with pytest.raises(ServiceError) as failure:
                await store.search("staging", [1, 0], 1)
            assert failure.value.status == 502
            assert "private" not in str(failure.value)

    asyncio.run(scenario())
