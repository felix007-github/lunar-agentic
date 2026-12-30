import asyncio
import hashlib
import json
import threading

import httpx
import pytest

from lunar_ai.app import create_app
from lunar_ai.client import AIClient
from lunar_ai.common.studio.errors import ServiceError
from lunar_ai.config import Settings
from lunar_ai.integrations.studio.embeddings import CachedEmbeddings
from lunar_ai.runtime.search.retrieval import DataBankVectors, retrieval_engine
from lunar_ai.runtime.studio.retrieval import DerivedCache
from lunar_ai.services.search import library_retrieval

TOKEN = "data-bank-test-internal-token"
DOCUMENTS = [
    {
        "itemId": "public-policy",
        "title": "Leave policy",
        "revision": "revision-one",
        "documentType": "business",
        "blocks": [{"id": "b000001", "text": "Annual vacation allowance is fifteen days."}],
    }
]


def settings(tmp_path, **overrides):
    return Settings(
        env_file=tmp_path / "missing.env",
        environ={
            "LUNAR_AI_TOKEN": TOKEN,
            "STUDIO_RETRIEVAL_PROVIDER": "qdrant",
            "STUDIO_AI_EMBEDDING_ENDPOINT": "http://embedding.test/v1",
            "STUDIO_AI_EMBEDDING_API_KEY": "fixture-only-private-key",
            "STUDIO_AI_EMBEDDING_MODEL": "fixture-model",
            "STUDIO_QDRANT_URL": "http://vectors.test",
            "STUDIO_QDRANT_COLLECTION": "private_studio_collection",
            **overrides,
        },
    )


def test_single_question_cache_hit_skips_worker_and_still_validates(tmp_path, monkeypatch):
    async def scenario():
        cache = DerivedCache()
        key = hashlib.sha256(b"question").hexdigest()

        def unexpected_lookup(*args):
            pytest.fail("In-memory hit should not require a batch lookup")

        monkeypatch.setattr(cache, "get_embeddings", unexpected_lookup)
        async with httpx.AsyncClient() as client:
            embeddings = CachedEmbeddings(settings(tmp_path).studio, client, cache)
            cache.put_embeddings(embeddings.namespace, {key: [1.0, 0.0]})
            assert cache.try_get_embedding("other", key) is None
            assert await embeddings.embed(["question"]) == [[1.0, 0.0]]
            cache.put_embeddings(embeddings.namespace, {key: [float("nan")]})
            with pytest.raises(ServiceError, match="vectors are invalid"):
                await embeddings.embed(["question"])

    asyncio.run(scenario())


def test_contended_question_cache_waits_in_worker(tmp_path, monkeypatch):
    async def scenario():
        cache = DerivedCache()
        key = hashlib.sha256(b"question").hexdigest()
        loop = asyncio.get_running_loop()
        caller = threading.get_ident()
        locked, reading = asyncio.Event(), asyncio.Event()
        release = threading.Event()
        lookup = cache.get_embeddings

        def hold_lock():
            with cache.lock:
                loop.call_soon_threadsafe(locked.set)
                assert release.wait(5)

        def worker_lookup(namespace, hashes):
            assert threading.get_ident() != caller
            loop.call_soon_threadsafe(reading.set)
            return lookup(namespace, hashes)

        monkeypatch.setattr(cache, "get_embeddings", worker_lookup)
        async with httpx.AsyncClient() as client:
            embeddings = CachedEmbeddings(settings(tmp_path).studio, client, cache)
            cache.put_embeddings(embeddings.namespace, {key: [1.0, 0.0]})
            async with asyncio.TaskGroup() as tasks:
                tasks.create_task(asyncio.to_thread(hold_lock))
                try:
                    await asyncio.wait_for(locked.wait(), 2)
                    pending = tasks.create_task(embeddings.embed(["question"]))
                    await asyncio.wait_for(reading.wait(), 2)
                    assert not pending.done()
                finally:
                    release.set()
            assert pending.result() == [[1.0, 0.0]]

    asyncio.run(scenario())


def test_background_embeddings_leave_capacity_for_question_batches(tmp_path):
    async def scenario():
        started = asyncio.Queue()
        release_background = asyncio.Event()

        async def embed(request):
            payload = json.loads(request.content)
            (text,) = payload["input"]
            started.put_nowait(text)
            if text == "first background batch":
                await release_background.wait()
            return httpx.Response(200, json={"data": [{"index": 0, "embedding": [1.0, 0.0]}]})

        config = settings(
            tmp_path, STUDIO_AI_EMBEDDING_CONCURRENCY="2", STUDIO_AI_EMBEDDING_BATCH_SIZE="1"
        ).studio
        async with httpx.AsyncClient(transport=httpx.MockTransport(embed)) as client:
            embeddings = CachedEmbeddings(config, client, DerivedCache())
            async with asyncio.TaskGroup() as tasks:
                background = tasks.create_task(
                    embeddings.embed(
                        ["first background batch", "second background batch"], background=True
                    )
                )
                assert await asyncio.wait_for(started.get(), 1) == "first background batch"
                assert await asyncio.wait_for(embeddings.embed(["question"]), 1) == [[1.0, 0.0]]
                assert await asyncio.wait_for(started.get(), 1) == "question"
                assert started.empty()
                release_background.set()
                assert await asyncio.wait_for(started.get(), 1) == "second background batch"
                assert await asyncio.wait_for(background, 1) == [[1.0, 0.0], [1.0, 0.0]]

    asyncio.run(scenario())


class Model:
    async def complete(self, messages):
        evidence = json.loads(messages[-1]["content"])["evidence"]
        return json.dumps(
            {
                "answer": "Fifteen days.",
                "citations": [{"chunkId": evidence[0]["chunkId"], "quote": evidence[0]["text"]}],
            }
        )


def test_pageindex_rpc_uses_only_the_ready_scoped_tree_and_can_force_mixed_retrieval(tmp_path):
    async def scenario():
        quote = "The evidence establishes the contractual deadline."
        background = "The committee reviewed the records."
        passage = f"{background} {quote}"
        sections = [
            {"id": "b1", "section": "Findings", "text": passage},
            {"id": "b2", "section": "Conclusions", "text": "The deadline is unchanged."},
        ]
        decisions = []

        class OutlineModel(Model):
            async def complete(self, messages):
                content = json.loads(messages[-1]["content"])
                if "outline" not in content:
                    return json.dumps(
                        {
                            "answer": quote,
                            "citations": [
                                {"chunkId": content["evidence"][0]["chunkId"], "quote": background}
                            ],
                        }
                    )
                assert quote not in messages[-1]["content"]
                candidates = content["outline"][0]["children"]
                decisions.append(candidates)
                return json.dumps({"ids": [part["id"] for part in candidates if part.get("id")]})

        app = create_app(
            settings(tmp_path, STUDIO_RETRIEVAL_PROVIDER="none"),
            overrides={"models": {"search": OutlineModel()}},
        )
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as http:
                client = AIClient("http://ai.test", TOKEN, client=http)
                bound = client.bind(await client.identity("search"))
                payload = {
                    "scope": "selected-report",
                    "query": "Quote the original sentence containing evidence.",
                    "lexicalEvidenceTerms": ["evidence"],
                    "documents": [{**DOCUMENTS[0], "blocks": sections}],
                }
                cold = await bound.call("search.library_retrieve", payload)
                assert cold["mode"] == "lexical" and not decisions
                await app.state.context.data_bank_pageindex.wait_for_indexing()
                ready = await bound.call("search.library_retrieve", payload)
                assert ready["mode"] == "pageindex"
                assert ready["_modelCalls"] == 1
                assert [hit["text"] for hit in ready["hits"]] == [passage]
                answer = await bound.call(
                    "search.library_answer", {"question": payload["query"], "retrieval": ready}
                )
                assert [source["text"] for source in answer["sources"]] == [quote]
                forced = await bound.call(
                    "search.library_retrieve", {**payload, "strategy": "hybrid"}
                )
                assert forced == cold
                assert len(decisions) == 1

    asyncio.run(scenario())


@pytest.mark.parametrize("preindex", [False, True])
def test_real_rpc_reuses_embedding_adapter_and_qdrant_in_an_independent_collection(
    tmp_path, preindex
):
    async def scenario():
        points, requests, embedding_batches = {}, [], []
        build_started, release_build = asyncio.Event(), asyncio.Event()

        def matching(query_filter):
            def matches(point):
                for condition in query_filter["must"]:
                    actual = point["payload"].get(condition["key"])
                    if "match" in condition:
                        match = condition["match"]
                        if "any" in match and actual not in match["any"]:
                            return False
                        if "value" in match and actual != match["value"]:
                            return False
                    if "range" in condition:
                        bounds = condition["range"]
                        if "gt" in bounds and not actual > bounds["gt"]:
                            return False
                        if "lte" in bounds and not actual <= bounds["lte"]:
                            return False
                return True

            return [point for point in points.values() if matches(point)]

        async def upstream(request):
            payload = json.loads(request.content) if request.content else {}
            requests.append((request.method, request.url.path, payload))
            if request.url.host == "embedding.test":
                embedding_batches.append(payload["input"])
                if payload["input"] != ["vacation"]:
                    build_started.set()
                    await release_build.wait()
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {"index": index, "embedding": [1.0, 0.0]}
                            for index, _ in enumerate(payload["input"])
                        ]
                    },
                )
            if request.method == "GET":
                return httpx.Response(
                    200,
                    json={
                        "result": {
                            "config": {"params": {"vectors": {"size": 2, "distance": "Cosine"}}}
                        }
                    },
                )
            if request.method == "PUT" and request.url.path.endswith("/points"):
                for point in payload["points"]:
                    assert set(point["payload"]) == {"chunkId", "storageId", "expiresAt", "ready"}
                    assert point["payload"]["ready"] is False
                points.update((point["id"], point) for point in payload["points"])
            if request.url.path.endswith("/points/count"):
                assert payload["exact"] is True
                assert {"key": "ready", "match": {"value": True}} in payload["filter"]["must"]
                return httpx.Response(
                    200, json={"result": {"count": len(matching(payload["filter"]))}}
                )
            if request.url.path.endswith("/points/payload"):
                for point in matching(payload["filter"]):
                    point["payload"].update(payload["payload"])
            if request.url.path.endswith("/points/delete"):
                for point in matching(payload["filter"]):
                    del points[point["id"]]
            if request.url.path.endswith("/points/query"):
                filters = {condition["key"]: condition for condition in payload["filter"]["must"]}
                assert filters["storageId"]["match"]["any"]
                assert filters["ready"]["match"]["value"] is True
                assert "gt" in filters["expiresAt"]["range"]
                assert payload["with_payload"] == ["chunkId"] and not payload["with_vector"]
                return httpx.Response(
                    200,
                    json={
                        "result": {
                            "points": [
                                {"payload": {"chunkId": point["payload"]["chunkId"]}}
                                for point in matching(payload["filter"])
                            ]
                        }
                    },
                )
            return httpx.Response(200, json={"result": {"status": "acknowledged"}})

        async with httpx.AsyncClient(transport=httpx.MockTransport(upstream)) as remote:
            app = create_app(
                settings(tmp_path), overrides={"http_client": remote, "models": {"search": Model()}}
            )
            async with app.router.lifespan_context(app):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as http:
                    client = AIClient("http://ai.test", TOKEN, client=http)
                    identity = await client.identity("search")
                    bound = client.bind(identity)
                    payload = {
                        "scope": "shared-library",
                        "libraryScope": "library-catalog",
                        "documents": DOCUMENTS,
                        "query": "vacation",
                    }
                    upload_snapshot = {
                        "scope": "library-index-worker",
                        "libraryScope": payload["libraryScope"],
                        "documents": DOCUMENTS,
                    }
                    try:
                        if preindex:
                            assert await asyncio.wait_for(
                                bound.call("search.library_preindex", upload_snapshot), 2
                            ) == {"status": "queued", "documentCount": 1}
                        else:
                            cold = await asyncio.wait_for(
                                bound.call("search.library_retrieve", payload), 2
                            )
                        await asyncio.wait_for(build_started.wait(), 2)
                        if preindex:
                            assert await asyncio.wait_for(
                                bound.call("search.library_preindex", upload_snapshot), 2
                            ) == {"status": "building", "documentCount": 1}
                            assert not app.state.context.data_bank_retrieval.cache
                            assert app.state.context.data_bank_pageindex is None
                            assert "search" not in app.state.context.models
                        else:
                            pending = await asyncio.wait_for(
                                bound.call("search.library_retrieve", payload), 2
                            )
                            assert cold["mode"] == pending["mode"] == "lexical"
                            assert cold["hits"] == pending["hits"]
                        assert not any(path.endswith("/points/query") for _, path, _ in requests)
                        assert ["vacation"] not in embedding_batches
                    finally:
                        release_build.set()
                    await asyncio.wait_for(
                        app.state.context.data_bank_retrieval.wait_for_indexing(), 2
                    )
                    if preindex:
                        assert await bound.call("search.library_preindex", upload_snapshot) == {
                            "status": "ready",
                            "documentCount": 1,
                        }
                    first = await bound.call("search.library_retrieve", payload)
                    second = await bound.call("search.library_retrieve", payload)
                    assert first == second
                    assert first["mode"] == "hybrid"
                    assert first["hits"][0]["denseRank"] == 1
                    assert first["hits"][0]["lexicalRank"] == 1
                    result = await bound.call(
                        "search.library_answer",
                        {"question": "vacation allowance?", "retrieval": first},
                    )
                    assert result["_modelCalls"] == 1
                    assert (
                        result["sources"][0]["locationQuote"] == DOCUMENTS[0]["blocks"][0]["text"]
                    )
        assert len(embedding_batches) == 2  # One source batch plus one cached query.
        stages = [
            path for method, path, _ in requests if method == "PUT" and path.endswith("/points")
        ]
        assert len(stages) == 1
        assert "__data_bank_" in stages[0]
        assert stages[0] != "/collections/private_studio_collection/points"
        assert any(path.endswith("/points/payload") for _, path, _ in requests)
        assert any(path.endswith("/points/delete") for _, path, _ in requests)

    asyncio.run(scenario())


def test_search_pin_covers_effective_data_bank_embedding_configuration(tmp_path):
    first = create_app(settings(tmp_path))
    second = create_app(settings(tmp_path, STUDIO_AI_EMBEDDING_MODEL="another-model"))
    identity = first.state.context.identities["search"]
    changed = second.state.context.identities["search"]
    assert identity["configurationFingerprint"] != changed["configurationFingerprint"]
    assert "fixture-only-private-key" not in json.dumps(identity)
    assert TOKEN not in json.dumps(identity)


def test_data_bank_qdrant_does_not_reuse_idle_http_connections(tmp_path, monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")

    async def scenario():
        connections = 0

        async def respond(reader, writer):
            nonlocal connections
            connections += 1
            header = f"X-Test-Connection: {connections}\r\n".encode("ascii")
            try:
                while True:
                    await reader.readuntil(b"\r\n\r\n")
                    writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\n" + header + b"\r\n")
                    await writer.drain()
            except (asyncio.IncompleteReadError, ConnectionError):
                pass
            finally:
                writer.close()
                await writer.wait_closed()

        server = await asyncio.start_server(respond, "127.0.0.1", 0)
        base_url = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        app = create_app(settings(tmp_path, STUDIO_QDRANT_URL=base_url))
        context = app.state.context
        async with server, app.router.lifespan_context(app):
            engine = retrieval_engine(context)
            shared = context.client
            vectors = engine.vectors.client
            assert engine.embeddings.client is shared
            assert vectors is not shared

            async def connection_ids(client):
                first = await client.get(base_url)
                second = await client.get(base_url)
                return first.headers["X-Test-Connection"], second.headers["X-Test-Connection"]

            shared_first, shared_second = await connection_ids(shared)
            assert shared_first == shared_second
            vector_first, vector_second = await connection_ids(vectors)
            assert vector_first != vector_second
            assert shared_first not in (vector_first, vector_second)
        assert shared.is_closed and vectors.is_closed

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("title", "text"),
    [
        pytest.param("A" * 127 + "😀", DOCUMENTS[0]["blocks"][0]["text"], id="astral-title"),
        pytest.param(
            DOCUMENTS[0]["title"],
            "Request approval." + " " * 3600 + "Annual vacation allowance is fifteen days.",
            id="whitespace-split",
        ),
    ],
)
def test_retrieval_preserves_offsets_for_documents_at_split_boundaries(tmp_path, title, text):
    async def scenario():
        app = create_app(settings(tmp_path, STUDIO_RETRIEVAL_PROVIDER="none"))
        documents = [{**DOCUMENTS[0], "title": title, "blocks": [{"id": "b000001", "text": text}]}]
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as http:
            client = AIClient("http://ai.test", TOKEN, client=http)
            result = await client.call(
                "search.library_retrieve",
                {"scope": "shared", "documents": documents, "query": "vacation"},
            )
        assert result["hits"]
        for hit in result["hits"]:
            assert hit["title"] == title
            assert hit["text"].strip()
            assert hit["text"] == text[hit["startOffset"] : hit["endOffset"]]

    asyncio.run(scenario())


@pytest.mark.parametrize("stream", [False, True], ids=["json", "stream"])
def test_slow_and_queued_retrieval_leaves_other_rpc_slots_available(tmp_path, stream):
    async def scenario():
        started, release = asyncio.Event(), asyncio.Event()

        class BlockingRetrieval:
            calls = 0

            async def retrieve_validated(self, request):
                assert isinstance(request, library_retrieval.RetrieveRequest)
                self.calls += 1
                started.set()
                await release.wait()
                return {"hits": []}

        engine = BlockingRetrieval()
        app = create_app(settings(tmp_path, LUNAR_AI_CONCURRENCY="1"))
        app.state.context.data_bank_retrieval = engine
        payload = {"scope": "shared", "documents": DOCUMENTS, "query": "vacation"}
        operation = "search.library_retrieve"

        async def retrieve(client):
            if stream:
                return [frame async for frame in client.stream(operation, payload)]
            return await client.call(operation, payload)

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as http:
            client = AIClient("http://ai.test", TOKEN, client=http)
            jobs = [asyncio.create_task(retrieve(client))]
            try:
                await asyncio.wait_for(started.wait(), 2)
                jobs.append(asyncio.create_task(retrieve(client)))
                identity = await asyncio.wait_for(client.identity("studio"), 2)
                assert identity["role"] == "studio"
                assert engine.calls == 1
                assert all(not job.done() for job in jobs)
            finally:
                release.set()
                await asyncio.gather(*jobs)
        assert engine.calls == 2

    asyncio.run(scenario())


def test_retrieval_rpc_validates_snapshot_once_and_matches_direct_search(tmp_path, monkeypatch):
    async def scenario():
        validated = []
        validate = library_retrieval.validate_request

        def record(payload):
            request = validate(payload)
            validated.append(request)
            return request

        monkeypatch.setattr(library_retrieval, "validate_request", record)
        app = create_app(settings(tmp_path, STUDIO_RETRIEVAL_PROVIDER="none"))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as http:
            client = AIClient("http://ai.test", TOKEN, client=http)
            result = await client.call(
                "search.library_retrieve",
                {
                    "scope": "shared",
                    "libraryScope": "team",
                    "documents": DOCUMENTS,
                    "query": "vacation",
                    "limit": 1,
                    "strategy": "hybrid",
                    "lexicalEvidenceTerms": ["vacation"],
                },
            )
        assert len(validated) == 1
        expected = await library_retrieval.DataBankRetrieval().retrieve(
            "shared",
            DOCUMENTS,
            "vacation",
            1,
            library_scope="team",
            lexical_evidence_terms=["vacation"],
        )
        assert len(validated) == 2
        assert result["hits"] == expected["hits"]
        assert result["hits"]
        assert result["indexId"] == expected["indexId"]
        assert result["lexicalEvidenceTerms"] == ["vacation"]

    asyncio.run(scenario())


def test_invalid_retrieval_payload_is_rejected_before_streaming(tmp_path):
    async def scenario():
        app = create_app(settings(tmp_path))
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://ai.test"
        ) as http:
            response = await http.post(
                "/internal/execute",
                headers={"X-Lunar-AI-Token": TOKEN},
                json={
                    "operation": "search.library_retrieve",
                    "payload": {
                        "scope": "shared",
                        "query": "question",
                        "documents": DOCUMENTS,
                        "endpoint": "http://untrusted.test",
                    },
                    "stream": True,
                },
            )
        assert response.status_code == 422
        assert response.headers["content-type"] == "application/json"
        assert response.json()["error"]["code"] == "invalid-library-retrieval"

    asyncio.run(scenario())


@pytest.mark.parametrize("overflow", ["documents", "text", "block"])
def test_snapshot_capacity_has_its_own_actionable_rpc_error(tmp_path, monkeypatch, overflow):
    if overflow == "documents":
        documents = [
            {**DOCUMENTS[0], "itemId": str(index)}
            for index in range(library_retrieval.MAX_DOCUMENTS + 1)
        ]
    elif overflow == "text":
        documents = DOCUMENTS
        monkeypatch.setattr(
            library_retrieval, "MAX_TEXT", len(documents[0]["blocks"][0]["text"]) - 1
        )
    else:
        text = "x" * (library_retrieval.MAX_BLOCK_TEXT + 1)
        documents = [
            {
                **DOCUMENTS[0],
                "blocks": [{"id": "oversized", "text": text}],
            }
        ]

    async def scenario():
        app = create_app(settings(tmp_path))
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://ai.test"
        ) as http:
            response = await http.post(
                "/internal/execute",
                headers={"X-Lunar-AI-Token": TOKEN},
                json={
                    "operation": "search.library_retrieve",
                    "payload": {"scope": "shared", "query": "question", "documents": documents},
                    "stream": True,
                },
            )
        assert response.status_code == 413
        error = response.json()["error"]
        assert error["code"] == "library-snapshot-too-large"
        assert "请指定资料 ID 或完整名称" in error["message"]

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("responses", "cause"),
    [
        ((httpx.RemoteProtocolError, None), None),
        ((httpx.RemoteProtocolError, httpx.RemoteProtocolError), httpx.RemoteProtocolError),
        ((httpx.ReadTimeout,), httpx.ReadTimeout),
        ((503,), httpx.HTTPStatusError),
    ],
)
def test_data_bank_query_retries_one_interrupted_connection_only(tmp_path, responses, cause):
    requests = []

    def respond(request):
        kind = responses[len(requests)]
        requests.append(request)
        if kind is None:
            return httpx.Response(
                200, json={"result": {"points": [{"payload": {"chunkId": "b1"}}]}}
            )
        if isinstance(kind, int):
            return httpx.Response(kind)
        raise kind("Mock transport failure", request=request)

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            vectors = DataBankVectors(settings(tmp_path).studio, client)
            if cause is None:
                assert await vectors.search(["version-id"], [1.0], 5) == ["b1"]
            else:
                with pytest.raises(ServiceError) as caught:
                    await vectors.search(["version-id"], [1.0], 5)
                assert caught.value.code == "vector-store-failed"
                assert isinstance(caught.value.__cause__, cause)

    asyncio.run(scenario())
    assert len(requests) == len(responses)
    assert all(request.method == "POST" for request in requests)
    assert all(request.url.path.endswith("/points/query") for request in requests)
    assert len({request.content for request in requests}) == 1


def test_data_bank_index_write_does_not_retry_interrupted_connection(tmp_path):
    requests = []

    def respond(request):
        requests.append(request)
        raise httpx.RemoteProtocolError("Mock interrupted write", request=request)

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            vectors = DataBankVectors(settings(tmp_path).studio, client)
            with pytest.raises(ServiceError) as caught:
                await vectors.prune_expired()
            assert isinstance(caught.value.__cause__, httpx.RemoteProtocolError)

    asyncio.run(scenario())
    assert len(requests) == 1
    assert requests[0].url.path.endswith("/points/delete")
