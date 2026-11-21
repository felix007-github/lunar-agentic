"""Studio response/error policy over the shared model HTTP transport."""

from contextlib import aclosing

import httpx
from lunar_gateway import GatewayConfig, GatewayError, OpenAICompatibleClient, ResponsePolicy

from ..core.errors import ServiceError

STUDIO_POLICY = ResponsePolicy(
    max_characters=2_000_000,
    length_unit="utf16",
    allow_empty=True,
    complete_finish="any",
    json_fallback=False,
    index_default_zero=False,
    allow_empty_stream=True,
    flush_partial_event=False,
    reject_nonstop_finish=False,
    total_timeout=True,
)


class GatewayClient:
    def __init__(self, settings, client: httpx.AsyncClient):
        self.settings, self.client = settings, client

    async def complete(self, messages, on_delta=None):
        settings = self.settings
        if settings.ai_provider != "gateway":
            raise ServiceError(503, "provider-unavailable", "No AI model provider is configured.")
        gateway = OpenAICompatibleClient(
            GatewayConfig(
                endpoint=str(settings.ai_gateway_endpoint),
                key=settings.ai_gateway_tenant_key.get_secret_value(),
                model=settings.ai_model,
                timeout_seconds=settings.ai_timeout_ms / 1000,
                max_retries=settings.ai_max_retries,
            ),
            STUDIO_POLICY,
            client=self.client,
        )
        try:
            if on_delta is None:
                return await gateway.complete(messages)
            chunks = []
            async with aclosing(gateway.stream(messages, on_delta=on_delta)) as stream:
                async for chunk in stream:
                    chunks.append(chunk)
            return "".join(chunks)
        except GatewayError as error:
            if error.category == "response":
                raise ServiceError(
                    502, "invalid-provider-response", "The AI model returned an invalid result."
                ) from None
            rejected = (
                error.category == "http"
                and error.http_status not in (408, 409, 429)
                and error.http_status < 500
            )
            raise ServiceError(
                502,
                "provider-failed",
                "The AI Gateway rejected the request."
                if rejected
                else "The AI Gateway request failed.",
            ) from None

    @staticmethod
    def check_status(response):
        # Compatibility for callers that used the old adapter's status helper.
        if response.status_code in (408, 409, 429) or response.status_code >= 500:
            raise httpx.TransportError("Retryable gateway response")
        if response.is_error:
            raise ServiceError(502, "provider-failed", "The AI Gateway rejected the request.")
