"""AI service credentials must never invalidate the browser's user session."""

import asyncio

import httpx
import pytest
from lunar_ai.client import AIClient

from lunar_api.common.errors import ServiceError as SearchError
from lunar_api.common.studio.errors import ServiceError as StudioError
from lunar_api.integrations.search.provider import Provider
from lunar_api.integrations.studio.provider import GatewayProvider
from lunar_api.integrations.studio.retrieval import RemoteRetrieval


@pytest.mark.parametrize("capability", ["search", "edit", "edit-stream", "retrieval"])
def test_ai_authentication_failure_is_an_upstream_error(capability):
    async def scenario():
        def reject(_request):
            return httpx.Response(
                401,
                json={
                    "error": {
                        "status": 401,
                        "code": "ai-unauthorized",
                        "message": "AI service authentication required.",
                    }
                },
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(reject)) as http:
            client = AIClient(
                base_url="http://ai.test", token="isolated-test-credential-12345", client=http
            )
            with pytest.raises((SearchError, StudioError)) as failure:
                if capability == "search":
                    await Provider({}, ai_client=client).complete([])
                elif capability == "retrieval":
                    await RemoteRetrieval(None, "test_scope", client=client)._call(
                        "retrieval.describe", {}
                    )
                else:

                    async def emit(_event, _data):
                        raise AssertionError("Unauthorized streams cannot emit editor changes.")

                    await GatewayProvider(client).respond(
                        {}, emit if capability == "edit-stream" else None
                    )
            assert failure.value.status == 502

    asyncio.run(scenario())
