"""Search model facade over the internal AI service; no upstream credentials."""

import copy
import hashlib
from contextlib import aclosing
from urllib.parse import urlparse

from lunar_ai.client import AIClient
from lunar_ai.config import public_model_config
from lunar_ai.errors import AIServiceError
from lunar_ai.integrations.models.errors import GatewayError
from lunar_ai.identity import validate as validate_identity
from lunar_ai.services.search.library_retrieval import LIBRARY_CAPACITY_MESSAGE

from lunar_api.common.errors import ServiceError


def model_identity(provider):
    public = provider.public()
    remote = getattr(provider, "ai_identity", None)
    return {
        "model": public.get("model"),
        "host": public.get("host"),
        "provider": public.get("provider"),
        "endpointHash": remote["model"]["endpointHash"]
        if remote is not None
        else hashlib.sha256(getattr(provider, "endpoint", "").encode()).hexdigest()[:16],
    }


def failure(error, *, streaming=False):
    if isinstance(error, AIServiceError):
        if error.code == "ai-unavailable":
            return ServiceError(503, "AI 服务暂时无法连接，请启动 lunar-ai 后重试。")
        if error.status == 401:
            return ServiceError(502, "AI 内部服务认证失败，请检查服务配置。")
        details = error.details
        if details.get("category"):
            error = GatewayError(
                details["category"],
                details.get("kind", "invalid"),
                error.message,
                details.get("http_status"),
            )
        else:
            return ServiceError(error.status, error.message)
    if error.category == "unconfigured":
        return ServiceError(503, "AI 服务未配置，请在 .env 中设置模型网关。")
    if error.category == "http":
        return ServiceError(502, f"模型网关返回 HTTP {error.http_status}。请检查权限、凭证或额度。")
    if error.kind == "incomplete":
        return ServiceError(
            502,
            "模型流提前结束，未保存为完整回答。"
            if streaming
            else "模型回答未完整结束，请缩短请求后重试。",
        )
    if error.kind == "too-large":
        return ServiceError(502, "模型回答过长。")
    if error.category == "transport":
        return ServiceError(
            502,
            "模型网关连接中断、响应无效或调用超时。"
            if streaming
            else "无法连接模型网关、响应无效或调用超时。",
        )
    return ServiceError(
        502, "模型流格式不受支持。" if streaming else "模型返回内容为空或格式不受支持。"
    )


class Provider:
    def __init__(self, config=None, *, ai_client=None):
        config = public_model_config("search") if config is None else config
        self.endpoint = (
            config.get("AI_GATEWAY_ENDPOINT") or config.get("AI_BASE_URL") or ""
        ).rstrip("/")
        self.model = config.get("AI_MODEL") or ""
        self.timeout = float(config.get("AI_TIMEOUT_MS") or 120_000) / 1000
        self.ai_client = ai_client or AIClient(
            base_url=config.get("LUNAR_AI_URL"),
            token=config.get("LUNAR_AI_TOKEN"),
            timeout=self.timeout + 10,
        )
        self.ai_identity = None

    async def bind_ai(self, identity=None):
        """Freeze the actual remote worker without changing a shared provider."""
        try:
            if self.ai_identity is not None:
                if identity is not None and identity != self.ai_identity:
                    raise AIServiceError(409, "ai-identity-changed", "AI identity changed.")
                return self
            descriptor = validate_identity(
                identity if identity is not None else await self.ai_client.identity("search"),
                role="search",
            )
            bound = copy.copy(self)
            bound.ai_client = self.ai_client.bind(descriptor)
            bound.ai_identity = descriptor
            return bound
        except AIServiceError as error:
            raise failure(error) from None

    def public(self):
        if self.ai_identity is not None:
            return {k: v for k, v in self.ai_identity["model"].items() if k != "endpointHash"}
        return {
            "configured": bool(self.endpoint and self.model),
            "model": self.model,
            "provider": "OpenAI-compatible Gateway",
            "host": urlparse(self.endpoint).netloc or None,
        }

    async def capability(self, operation, payload):
        library_retrieval = operation == "search.library_retrieve"
        try:
            if library_retrieval:
                return await self.ai_client.call(operation, payload, enforce_request_limit=True)
            return await self.ai_client.call(operation, payload)
        except AIServiceError as error:
            if library_retrieval and error.status == 413:
                raise ServiceError(413, LIBRARY_CAPACITY_MESSAGE) from None
            if (
                operation == "search.library_answer"
                and error.status == 502
                and error.code == "invalid-library-answer"
            ):
                # The caller can retry a PageIndex answer that lacked valid original evidence.
                raise
            raise failure(error) from None

    async def complete(self, messages):
        result = await self.capability("model.complete", {"role": "search", "messages": messages})
        return result["text"]

    async def stream(self, messages):
        try:
            async with aclosing(
                self.ai_client.stream("model.stream", {"role": "search", "messages": messages})
            ) as events:
                async for event in events:
                    if event.get("type") != "delta" or not isinstance(event.get("text"), str):
                        raise ServiceError(502, "AI 服务返回了无效的文本片段。")
                    yield event["text"]
        except AIServiceError as error:
            raise failure(error, streaming=True) from None
