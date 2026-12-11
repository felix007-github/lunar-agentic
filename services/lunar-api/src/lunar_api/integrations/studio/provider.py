"""Business-side adapter for AI-owned editing and validation capabilities."""

from contextlib import aclosing

from lunar_ai.client import AIClient
from lunar_ai.errors import AIServiceError

from lunar_api.common.studio.errors import ServiceError


class GatewayProvider:
    id = "openai-compatible-gateway"

    def __init__(self, client: AIClient | None = None):
        self.client = client or AIClient(timeout=600)

    async def _bound_client(self):
        try:
            identify = getattr(self.client, "identity", None)
            bind = getattr(self.client, "bind", None)
            if callable(identify) and callable(bind):
                return bind(await identify("studio"))
            return self.client
        except AIServiceError as error:
            status = 502 if error.status == 401 else error.status
            raise ServiceError(status, error.code, error.message) from None

    async def _call(self, operation, request):
        try:
            client = await self._bound_client()
            return await client.call(operation, {"request": request})
        except AIServiceError as error:
            status = 502 if error.status == 401 else error.status
            raise ServiceError(status, error.code, error.message) from None

    async def respond(self, request, emit=None):
        if emit is None:
            return await self._call("studio.respond", request)
        result = None
        try:
            client = await self._bound_client()
            async with aclosing(
                client.stream("studio.respond_stream", {"request": request})
            ) as events:
                async for item in events:
                    if item.get("type") == "event":
                        await emit(item["event"], item["data"])
                    elif item.get("type") == "result":
                        result = item["value"]
            if result is None:
                raise ServiceError(502, "invalid-provider-response", "AI response ended early.")
            return result
        except AIServiceError as error:
            status = 502 if error.status == 401 else error.status
            raise ServiceError(status, error.code, error.message) from None

    async def chat_consolidation(self, request):
        return await self._call("studio.consolidation", request)

    async def validate_consolidation(self, request):
        return await self._call("studio.validation", request)


class UnconfiguredProvider:
    id = "unconfigured"

    async def respond(self, request, emit=None):
        raise ServiceError(503, "provider-unavailable", "No AI model provider is configured.")

    async def chat_consolidation(self, request):
        raise ServiceError(
            503,
            "consolidation-chat-provider-unavailable",
            "The configured AI provider does not support consolidation chat.",
        )

    async def validate_consolidation(self, request):
        raise ServiceError(
            503,
            "validation-provider-unavailable",
            "The configured AI provider does not support validation.",
        )
