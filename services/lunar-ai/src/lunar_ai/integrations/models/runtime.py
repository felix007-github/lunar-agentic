"""Role-specific model policy, credentials and streaming live only in the AI worker."""

from contextlib import aclosing
from urllib.parse import urlparse

from lunar_ai.errors import AIServiceError
from lunar_ai.integrations.models import (
    GatewayConfig,
    GatewayError,
    OpenAICompatibleClient,
    ResponsePolicy,
)
from lunar_ai.runtime.operation import rpc_operation

SEARCH_POLICY = ResponsePolicy(100_000, "codepoints", False, "none_or_stop", True, True, False)
STUDIO_POLICY = ResponsePolicy(
    2_000_000,
    "utf16",
    True,
    "any",
    False,
    False,
    True,
    flush_partial_event=False,
    reject_nonstop_finish=False,
    total_timeout=True,
)


def failure(error, role="search"):
    if role == "studio":
        if error.category == "response":
            return AIServiceError(
                502, "invalid-provider-response", "The AI model returned an invalid result."
            )
        rejected = (
            error.category == "http"
            and error.http_status not in (408, 409, 429)
            and error.http_status is not None
            and error.http_status < 500
        )
        return AIServiceError(
            502,
            "provider-failed",
            "The AI Gateway rejected the request."
            if rejected
            else "The AI Gateway request failed.",
        )
    return AIServiceError(
        503 if error.category == "unconfigured" else 502,
        "model-" + error.kind,
        error.reason,
        details={"category": error.category, "kind": error.kind, "http_status": error.http_status},
    )


class Model:
    def __init__(self, config, role, client):
        self.config = config
        self.role = role
        self.client = client
        self.endpoint = (
            config.get("AI_GATEWAY_ENDPOINT") or config.get("AI_BASE_URL") or ""
        ).rstrip("/")
        self.model = config.get("AI_MODEL") or ""
        self.policy = STUDIO_POLICY if role == "studio" else SEARCH_POLICY

    def public(self):
        return {
            "configured": bool(self.endpoint and self.model),
            "model": self.model,
            "provider": "OpenAI-compatible Gateway",
            "host": urlparse(self.endpoint).netloc or None,
        }

    def transport(self):
        if self.role == "studio" and self.config.get("AI_PROVIDER", "none") != "gateway":
            raise AIServiceError(503, "provider-unavailable", "No AI model provider is configured.")
        return OpenAICompatibleClient(
            GatewayConfig(
                endpoint=self.endpoint,
                key=self.config.get("AI_GATEWAY_TENANT_KEY") or self.config.get("AI_API_KEY") or "",
                model=self.model,
                timeout_seconds=float(
                    self.config.get("AI_TIMEOUT_MS") or (60000 if self.role == "studio" else 120000)
                )
                / 1000,
                max_retries=int(self.config.get("AI_MAX_RETRIES", 2))
                if self.role == "studio"
                else 0,
            ),
            self.policy,
            client=self.client,
        )

    async def complete(self, messages, on_delta=None):
        try:
            if on_delta is None:
                return await self.transport().complete(messages)
            chunks = []
            async with aclosing(self.transport().stream(messages, on_delta=on_delta)) as stream:
                async for chunk in stream:
                    chunks.append(chunk)
            return "".join(chunks)
        except GatewayError as error:
            raise failure(error, self.role) from None

    async def stream(self, messages):
        try:
            async with aclosing(self.transport().stream(messages)) as stream:
                async for chunk in stream:
                    yield chunk
        except GatewayError as error:
            raise failure(error, self.role) from None


def request(payload, _context=None):
    if (
        not isinstance(payload, dict)
        or set(payload) != {"role", "messages"}
        or payload["role"] not in ("search", "studio")
        or not isinstance(payload["messages"], list)
        or len(payload["messages"]) > 1000
        or any(
            not isinstance(item, dict)
            or not isinstance(item.get("content"), str)
            or item.get("role") not in ("system", "user", "assistant", "tool")
            for item in payload["messages"]
        )
    ):
        raise AIServiceError(422, "invalid-model-request", "Invalid model request.")
    return payload["role"], payload["messages"]


def register(operations):
    @rpc_operation(request)
    async def complete(validated, context):
        role, messages = validated
        return {"text": await context.model(role).complete(messages)}

    @rpc_operation(request)
    async def stream(validated, context):
        role, messages = validated

        async def events():
            async for delta in context.model(role).stream(messages):
                yield {"type": "delta", "text": delta}

        return events()

    operations.update({"model.complete": complete, "model.stream": stream})
