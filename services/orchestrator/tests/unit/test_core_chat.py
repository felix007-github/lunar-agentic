import asyncio
import json

import httpx
import pytest

from orchestrator.core.errors import ServiceError
from orchestrator.infrastructure.core_chat import CoreChatStore


def message():
    return {
        "id": "turn-user",
        "review_case_id": "doc",
        "sequence": 1,
        "role": "user",
        "content": "hello",
        "status": "pending",
        "metadata_json": {},
        "created_at": "2026-10-31T00:00:00Z",
    }


def test_core_client_filters_writes_and_validates_document_boundary():
    async def scenario():
        def handler(request):
            assert str(request.url).startswith("http://core.test/api/review-cases/")
            if request.method == "PUT":
                assert set(json.loads(request.content)) == {
                    "role",
                    "content",
                    "status",
                    "metadata_json",
                }
                return httpx.Response(200, json=message())
            return httpx.Response(200, json={"items": [message()], "has_more": False})

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            store = CoreChatStore("http://core.test/api", client)
            assert (
                await store.save("doc", "turn-user", {**message(), "operations": "not-sent"})
                == message()
            )
            assert (await store.list("doc"))["items"] == [message()]
            with pytest.raises(ServiceError) as failure:
                await store.list("another-document")
            assert failure.value.code == "invalid-chat-history"

    asyncio.run(scenario())


def test_missing_messages_and_core_failures():
    async def scenario():
        for status in (404, 500):
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(lambda request, status=status: httpx.Response(status))
            ) as client:
                store = CoreChatStore("http://core.test/api", client)
                if status == 404:
                    assert await store.get("doc", "missing") is None
                with pytest.raises(ServiceError) as failure:
                    await store.list("doc")
                assert failure.value.status == (404 if status == 404 else 503)

    asyncio.run(scenario())
