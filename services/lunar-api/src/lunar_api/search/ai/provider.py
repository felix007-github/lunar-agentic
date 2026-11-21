"""Service configuration and public error mapping over the shared model transport."""

from contextlib import aclosing
from urllib.parse import urlparse

import httpx
from lunar_gateway import (
    GatewayConfig,
    GatewayError,
    OpenAICompatibleClient,
    ResponsePolicy,
    load_config,
    parse_content,
)

from lunar_api.search.core.paths import SERVICE_ROOT
from lunar_api.search.core.protocol import ServiceError

POLICY = ResponsePolicy(
    max_characters=100_000, length_unit="codepoints", allow_empty=False,
    complete_finish="none_or_stop", json_fallback=True, index_default_zero=True,
    allow_empty_stream=False, total_timeout=False,
)


def failure(error, *, streaming=False):
    if error.category == "unconfigured":
        return ServiceError(503, "AI 服务未配置，请在 .env 中设置模型网关。")
    if error.category == "http":
        return ServiceError(502, f"模型网关返回 HTTP {error.http_status}。请检查权限、凭证或额度。")
    if error.kind == "incomplete":
        return ServiceError(502, "模型流提前结束，未保存为完整回答。" if streaming else "模型回答未完整结束，请缩短请求后重试。")
    if error.kind == "too-large":
        return ServiceError(502, "模型回答过长。")
    if error.category == "transport":
        return ServiceError(502, "模型网关连接中断、响应无效或调用超时。" if streaming else "无法连接模型网关、响应无效或调用超时。")
    return ServiceError(502, "模型流格式不受支持。" if streaming else "模型返回内容为空或格式不受支持。")


class Provider:
    def __init__(self, config=None):
        config = load_config(SERVICE_ROOT / ".env") if config is None else config
        self.endpoint = (config.get("AI_GATEWAY_ENDPOINT") or config.get("AI_BASE_URL") or "").rstrip("/")
        self.key = config.get("AI_GATEWAY_TENANT_KEY") or config.get("AI_API_KEY") or ""
        self.model = config.get("AI_MODEL") or ""
        self.timeout = float(config.get("AI_TIMEOUT_MS") or 120_000) / 1000
        self.configuration()

    def configuration(self):
        return GatewayConfig(
            endpoint=self.endpoint, key=self.key, model=self.model,
            timeout_seconds=self.timeout, max_retries=0,
        )

    def public(self):
        return {"configured": bool(self.endpoint and self.model), "model": self.model,
                "provider": "OpenAI-compatible Gateway", "host": urlparse(self.endpoint).netloc or None}

    def options(self, messages, stream):
        if not self.endpoint or not self.model:
            raise ServiceError(503, "AI 服务未配置，请在 .env 中设置模型网关。")
        return {"url": self.endpoint + "/chat/completions",
                "headers": {"Authorization": f"Bearer {self.key}"} if self.key else {},
                "json": {"model": self.model, "messages": messages, "stream": stream}}

    @staticmethod
    def check_status(response):
        try:
            OpenAICompatibleClient.check_status(response)
        except GatewayError as error:
            raise failure(error) from error

    @staticmethod
    def content(data):
        try:
            return parse_content(data, POLICY)
        except GatewayError as error:
            raise failure(error) from error

    async def complete(self, messages):
        try:
            async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=False) as client:
                return await OpenAICompatibleClient(self.configuration(), POLICY, client=client).complete(messages)
        except GatewayError as error:
            raise failure(error) from error

    async def stream(self, messages):
        try:
            async with (
                httpx.AsyncClient(timeout=self.timeout, follow_redirects=False) as client,
                aclosing(OpenAICompatibleClient(self.configuration(), POLICY, client=client).stream(messages)) as chunks,
            ):
                async for chunk in chunks:
                    yield chunk
        except GatewayError as error:
            raise failure(error, streaming=True) from error
