import json
import os
from pathlib import Path
from legal_search.core.paths import SERVICE_ROOT
from urllib.parse import urlparse

import httpx
from dotenv import dotenv_values

from legal_search.core.protocol import ServiceError, iter_events


class Provider:
    def __init__(self, config=None):
        if config is None:
            def read_config(path,seen):
                path=Path(path).resolve()
                if path in seen or len(seen)>=4:raise ValueError("AI_ENV_FILE 引用循环或层级过深。")
                local=dict(dotenv_values(path,encoding="utf-8-sig"));reference=local.get("AI_ENV_FILE")
                inherited=read_config(path.parent/reference,seen|{path}) if reference else {}
                return {**inherited,**local}
            config=read_config(SERVICE_ROOT/".env",set())
            if os.getenv("AI_ENV_FILE"):config={**config,**read_config(os.environ["AI_ENV_FILE"],set())}
            config={**config,**os.environ}
        self.endpoint = (config.get("AI_GATEWAY_ENDPOINT") or config.get("AI_BASE_URL") or "").rstrip("/")
        self.key = config.get("AI_GATEWAY_TENANT_KEY") or config.get("AI_API_KEY") or ""
        self.model = config.get("AI_MODEL") or ""
        self.timeout = float(config.get("AI_TIMEOUT_MS") or 120_000) / 1000
        if self.endpoint:
            url = urlparse(self.endpoint)
            if url.scheme not in ("http", "https") or not url.netloc or url.username or url.password or url.query or url.fragment:
                raise ValueError("AI endpoint 必须是无凭证、无查询参数的 HTTP(S) URL。")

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
        if response.is_error:
            raise ServiceError(502, f"模型网关返回 HTTP {response.status_code}。请检查权限、凭证或额度。")

    @staticmethod
    def content(data):
        try:
            choice = data["choices"][0]
            content = choice["message"]["content"]
            if not isinstance(content, str) or not content.strip() or len(content) > 100_000:
                raise ValueError
            if choice.get("finish_reason") not in (None, "stop"):
                raise ServiceError(502, "模型回答未完整结束，请缩短请求后重试。")
            return content
        except (ValueError, KeyError, IndexError, TypeError) as error:
            raise ServiceError(502, "模型返回内容为空或格式不受支持。") from error

    async def complete(self, messages):
        try:
            async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=False) as client:
                response = await client.post(**self.options(messages, False))
                self.check_status(response)
                return self.content(response.json())
        except (httpx.HTTPError, ValueError) as error:
            raise ServiceError(502, "无法连接模型网关、响应无效或调用超时。") from error

    async def stream(self, messages):
        try:
            async with httpx.AsyncClient(timeout=self.timeout, follow_redirects=False) as client:
                async with client.stream("POST", **self.options(messages, True)) as response:
                    self.check_status(response)
                    if "text/event-stream" not in response.headers.get("content-type", ""):
                        await response.aread()
                        yield self.content(response.json())
                        return
                    total, finished = 0, False
                    async for _, text in iter_events(response.aiter_lines()):
                        if text == "[DONE]":
                            break
                        item = json.loads(text)
                        if "error" in item:
                            raise ServiceError(502, "模型流返回错误。")
                        for choice in item.get("choices", []):
                            if choice.get("index", 0) != 0:
                                continue
                            delta = choice.get("delta", {}).get("content")
                            if delta:
                                if not isinstance(delta, str):
                                    raise ServiceError(502, "模型流格式不受支持。")
                                total += len(delta)
                                if total > 100_000:
                                    raise ServiceError(502, "模型回答过长。")
                                yield delta
                            if choice.get("finish_reason") == "stop":
                                finished = True
                            elif choice.get("finish_reason"):
                                raise ServiceError(502, "模型回答未完整结束。")
                    if not finished or not total:
                        raise ServiceError(502, "模型流提前结束，未保存为完整回答。")
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            raise ServiceError(502, "模型网关连接中断、响应无效或调用超时。") from error
