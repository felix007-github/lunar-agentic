import asyncio
import json

import httpx
import pytest

from lunar_api.studio.core.config import Settings
from lunar_api.studio.core.errors import ServiceError
from lunar_api.studio.infrastructure.embeddings import CachedEmbeddings
from lunar_api.studio.infrastructure.storage import RetrievalStorage


def settings(**overrides):
    return Settings(
        _env_file=None,
        **{
            "retrieval_provider": "qdrant",
            "ai_embedding_endpoint": "http://embedding.test/v1",
            "ai_embedding_api_key": "test-only",
            "ai_embedding_model": "model",
            "ai_embedding_batch_size": 1,
            "ai_embedding_concurrency": 2,
            "ai_embedding_max_retries": 0,
            **overrides,
        },
    )


def test_concurrent_ordered_deduplicated_embeddings_survive_restart(tmp_path):
    async def scenario():
        calls, active, peak = [], 0, 0
        two_started = asyncio.Event()

        async def handler(request):
            nonlocal active, peak
            payload = json.loads(request.content)
            assert request.url.path == "/v1/embeddings"
            assert request.headers["authorization"] == "Bearer test-only"
            text = payload["input"][0]
            calls.append(text)
            active += 1
            peak = max(peak, active)
            if active == 2:
                two_started.set()
            await two_started.wait()
            active -= 1
            return httpx.Response(200, json={"data": [{"index": 0, "embedding": [len(text), 1]}]})

        path = tmp_path / "retrieval.db"
        config = settings()
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            embedder = CachedEmbeddings(config, client, RetrievalStorage(path))
            values = await embedder.embed(["a", "bb", "a", "ccc"])
            assert values == [[1, 1], [2, 1], [1, 1], [3, 1]]
            assert len(calls) == 3 and peak == 2
            restarted = CachedEmbeddings(config, client, RetrievalStorage(path))
            assert await restarted.embed(["ccc", "a"]) == [[3, 1], [1, 1]]
            assert len(calls) == 3
            await restarted.embed(["new text", "a"])
            assert calls[-1] == "new text" and len(calls) == 4

    asyncio.run(scenario())


def test_concurrency_limit_shared_by_simultaneous_requests(tmp_path):
    async def scenario():
        active, peak = 0, 0

        async def handler(request):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0)
            active -= 1
            return httpx.Response(200, json={"data": [{"index": 0, "embedding": [1, 0]}]})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            embedder = CachedEmbeddings(settings(), client, RetrievalStorage(tmp_path / "cache.db"))
            await asyncio.gather(*(embedder.embed([f"text-{n}"]) for n in range(10)))
            assert peak <= 2

    asyncio.run(scenario())


def test_model_serving_contract_and_reordered_openai_indices(tmp_path):
    async def scenario():
        for provider in ("model-serving", "openai-compatible"):

            def handler(request, provider=provider):
                body = json.loads(request.content)
                if provider == "model-serving":
                    assert request.url.path == "/v1/embeddings/model"
                    assert body == {"texts": ["a", "b"]}
                    return httpx.Response(200, json={"vectors": [[1, 0], [0, 1]]})
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {"index": 1, "embedding": [0, 1]},
                            {"index": 0, "embedding": [1, 0]},
                        ]
                    },
                )

            config = settings(
                ai_embedding_provider=provider,
                ai_embedding_batch_size=2,
                ai_embedding_endpoint="http://embedding.test",
            )
            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                embedder = CachedEmbeddings(
                    config, client, RetrievalStorage(tmp_path / f"{provider}.db")
                )
                assert await embedder.embed(["a", "b"]) == [[1, 0], [0, 1]]

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "payload",
    [
        {"data": []},
        {"data": [{"index": 0, "embedding": [True, 1]}]},
        {"data": [{"index": 1, "embedding": [1, 0]}]},
        {"data": [{"index": 0, "embedding": []}]},
        {"data": "invalid"},
        [],
    ],
)
def test_invalid_provider_results_fail_closed(tmp_path, payload):
    async def scenario():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
        ) as client:
            embedder = CachedEmbeddings(settings(), client, RetrievalStorage(tmp_path / "cache.db"))
            with pytest.raises(ServiceError) as failure:
                await embedder.embed(["a"])
            assert failure.value.status == 502
            assert embedder.storage.get_embeddings(embedder.namespace, ["a"]) == {}

    asyncio.run(scenario())


def test_transient_retry_is_bounded_and_4xx_not_retried(tmp_path):
    async def scenario():
        for status, expected in ((503, 2), (401, 1)):
            calls = 0

            def handler(request, status=status):
                nonlocal calls
                calls += 1
                return httpx.Response(status, json={"secret": "do-not-return"})

            async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
                config = settings(ai_embedding_max_retries=1)
                embedder = CachedEmbeddings(
                    config, client, RetrievalStorage(tmp_path / f"{status}.db")
                )
                with pytest.raises(ServiceError) as failure:
                    await embedder.embed(["a"])
                assert calls == expected and "secret" not in str(failure.value)

    asyncio.run(scenario())


def test_cancellation_releases_all_inflight_workers(tmp_path):
    async def scenario():
        active = 0
        started = asyncio.Event()

        async def handler(request):
            nonlocal active
            active += 1
            if active == 2:
                started.set()
            try:
                await asyncio.Event().wait()
            finally:
                active -= 1

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            embedder = CachedEmbeddings(settings(), client, RetrievalStorage(tmp_path / "cache.db"))
            task = asyncio.create_task(embedder.embed(["a", "b", "c"]))
            await asyncio.wait_for(started.wait(), 2)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert active == 0

    asyncio.run(scenario())
