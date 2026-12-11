import asyncio
import json

import httpx

from lunar_ai.app import create_app
from lunar_ai.client import AIClient
from lunar_ai.config import Settings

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


class Model:
    async def complete(self, messages):
        evidence = json.loads(messages[-1]["content"])["evidence"]
        return json.dumps(
            {
                "answer": "Fifteen days.",
                "citations": [{"chunkId": evidence[0]["chunkId"], "quote": evidence[0]["text"]}],
            }
        )


def test_real_rpc_reuses_embedding_adapter_and_qdrant_in_an_independent_collection(tmp_path):
    async def scenario():
        points, requests, embedding_batches = {}, [], []

        def upstream(request):
            payload = json.loads(request.content) if request.content else {}
            requests.append((request.method, request.url.path, payload))
            if request.url.host == "embedding.test":
                embedding_batches.append(payload["input"])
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
                points.update((point["id"], point) for point in payload["points"])
            if request.url.path.endswith("/points/query"):
                storage = payload["filter"]["must"][0]["match"]["value"]
                return httpx.Response(
                    200,
                    json={
                        "result": {
                            "points": [
                                point
                                for point in points.values()
                                if point["payload"]["storageId"] == storage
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
                        "documents": DOCUMENTS,
                        "query": "vacation",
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

    asyncio.run(scenario())
