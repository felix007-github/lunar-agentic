"""HTTP/SSE adapter. All differences between callers are explicit response policy."""

import asyncio
import json
import math
from collections.abc import AsyncIterator
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from typing import Literal
from urllib.parse import urlsplit

import httpx

from lunar_ai.integrations.models.errors import GatewayError


@dataclass(frozen=True)
class GatewayConfig:
    endpoint: str
    key: str = field(repr=False)
    model: str
    timeout_seconds: float
    max_retries: int

    def __post_init__(self):
        if self.endpoint:
            try:
                parsed = urlsplit(self.endpoint)
                httpx.URL(self.endpoint)
            except (ValueError, httpx.InvalidURL):
                raise ValueError("Gateway endpoint must be a valid HTTP(S) URL.") from None
            if (
                parsed.scheme not in ("http", "https")
                or not parsed.netloc
                or parsed.username
                or parsed.password
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError(
                    "Gateway endpoint must be an HTTP(S) URL without credentials or query."
                )
        if not math.isfinite(self.timeout_seconds) or self.timeout_seconds <= 0:
            raise ValueError("Gateway timeout must be finite and positive.")
        if type(self.max_retries) is not int or not 0 <= self.max_retries <= 5:
            raise ValueError("Gateway retries must be an integer from zero to five.")


@dataclass(frozen=True)
class ResponsePolicy:
    max_characters: int
    length_unit: Literal["codepoints", "utf16"]
    allow_empty: bool
    complete_finish: Literal["any", "none_or_stop"]
    json_fallback: bool
    index_default_zero: bool
    allow_empty_stream: bool
    flush_partial_event: bool = True
    reject_nonstop_finish: bool = True
    total_timeout: bool = False

    def __post_init__(self):
        if type(self.max_characters) is not int or self.max_characters < 1:
            raise ValueError("Response character limit must be a positive integer.")
        if self.length_unit not in ("codepoints", "utf16"):
            raise ValueError("Unsupported response length unit.")
        if self.complete_finish not in ("any", "none_or_stop"):
            raise ValueError("Unsupported completion finish policy.")


def size(value, policy):
    return (
        len(value)
        if policy.length_unit == "codepoints"
        else len(value.encode("utf-16-le", errors="surrogatepass")) // 2
    )


def invalid(kind="invalid-content", reason="The model response is invalid."):
    return GatewayError("response", kind, reason)


def parse_content(data, policy: ResponsePolicy) -> str:
    try:
        choice = data["choices"][0]
        content = choice["message"]["content"]
        if not isinstance(content, str) or (not policy.allow_empty and not content.strip()):
            raise invalid()
        if size(content, policy) > policy.max_characters:
            raise invalid("too-large", "The model response exceeds the character limit.")
        if policy.complete_finish == "none_or_stop" and choice.get("finish_reason") not in (
            None,
            "stop",
        ):
            raise invalid("incomplete", "The model response did not finish completely.")
        return content
    except (ValueError, KeyError, IndexError, TypeError):
        raise invalid() from None


async def events(lines, *, flush_partial):
    data = []
    async for line in lines:
        if line.startswith("data:"):
            data.append(line[5:].lstrip(" "))
            if sum(map(len, data)) > 2_000_000:
                raise invalid("too-large", "The model stream event exceeds the character limit.")
        elif not line and data:
            yield "\n".join(data)
            data = []
    if data and flush_partial:
        yield "\n".join(data)


class OpenAICompatibleClient:
    def __init__(self, config: GatewayConfig, policy: ResponsePolicy, *, client=None):
        self.config, self.policy = config, policy
        self._owned = client is None
        self.client = (
            client
            if client is not None
            else httpx.AsyncClient(timeout=config.timeout_seconds, follow_redirects=False)
        )

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        await self.aclose()

    async def aclose(self):
        if self._owned:
            await self.client.aclose()

    def options(self, messages, stream):
        if not self.config.endpoint or not self.config.model:
            raise GatewayError("unconfigured", "unconfigured", "No model Gateway is configured.")
        return {
            "url": self.config.endpoint.rstrip("/") + "/chat/completions",
            "headers": {"Authorization": "Bearer " + self.config.key} if self.config.key else {},
            "json": {"model": self.config.model, "messages": messages, "stream": stream},
            "timeout": self.config.timeout_seconds,
        }

    @staticmethod
    def check_status(response):
        if response.is_error:
            raise GatewayError(
                "http",
                "http-status",
                "The model Gateway rejected the request.",
                response.status_code,
            )

    @staticmethod
    def retryable(error):
        return error.category == "transport" or (
            error.category == "http"
            and (error.http_status in (408, 409, 429) or error.http_status >= 500)
        )

    async def complete(self, messages) -> str:
        options = self.options(messages, False)
        for attempt in range(self.config.max_retries + 1):
            try:
                async with asyncio.timeout(
                    self.config.timeout_seconds if self.policy.total_timeout else None
                ):
                    response = await self.client.post(**options)
                    self.check_status(response)
                    return parse_content(response.json(), self.policy)
            except (httpx.HTTPError, TimeoutError):
                error = GatewayError("transport", "transport", "The model Gateway request failed.")
            except (ValueError, KeyError, IndexError, TypeError, AttributeError):
                raise invalid() from None
            except GatewayError as exc:
                error = exc
            if attempt == self.config.max_retries or not self.retryable(error):
                raise error from None
            await asyncio.sleep(0.25 * 2**attempt)
        raise AssertionError("Unreachable Gateway retry state")

    async def timed_lines(self, response, deadline):
        iterator = response.aiter_lines().__aiter__()
        while True:
            try:
                async with asyncio.timeout_at(deadline):
                    line = await anext(iterator)
            except StopAsyncIteration:
                return
            # Never leave a timeout scope active while the caller consumes a yield.
            yield line

    async def stream(self, messages, *, on_delta=None) -> AsyncIterator[str]:
        options = self.options(messages, True)
        for attempt in range(self.config.max_retries + 1):
            started = False
            deadline = (
                asyncio.get_running_loop().time() + self.config.timeout_seconds
                if self.policy.total_timeout
                else None
            )
            try:
                async with AsyncExitStack() as stack:
                    async with asyncio.timeout_at(deadline):
                        response = await stack.enter_async_context(
                            self.client.stream("POST", **options)
                        )
                    self.check_status(response)
                    started = True
                    if (
                        self.policy.json_fallback
                        and "text/event-stream" not in response.headers.get("content-type", "")
                    ):
                        async with asyncio.timeout_at(deadline):
                            await response.aread()
                        chunk = parse_content(response.json(), self.policy)
                        if on_delta:
                            async with asyncio.timeout_at(deadline):
                                await on_delta(chunk)
                        yield chunk
                        return
                    total, finished = 0, False
                    async for text in events(
                        self.timed_lines(response, deadline),
                        flush_partial=self.policy.flush_partial_event,
                    ):
                        if text == "[DONE]":
                            break
                        value = json.loads(text)
                        if "error" in value:
                            raise invalid("stream-error", "The model stream returned an error.")
                        for choice in value.get("choices", []):
                            if (
                                choice.get("index", 0 if self.policy.index_default_zero else None)
                                != 0
                            ):
                                continue
                            delta = choice.get("delta", {}).get("content")
                            if delta:
                                if not isinstance(delta, str):
                                    raise invalid()
                                total += size(delta, self.policy)
                                if total > self.policy.max_characters:
                                    raise invalid(
                                        "too-large",
                                        "The model response exceeds the character limit.",
                                    )
                                if on_delta:
                                    async with asyncio.timeout_at(deadline):
                                        await on_delta(delta)
                                yield delta
                            finish = choice.get("finish_reason")
                            if finish == "stop":
                                finished = True
                            elif finish and self.policy.reject_nonstop_finish:
                                raise invalid(
                                    "incomplete", "The model response did not finish completely."
                                )
                    if not finished or (not total and not self.policy.allow_empty_stream):
                        raise invalid("incomplete", "The model stream ended before completion.")
                    return
            except (httpx.HTTPError, TimeoutError):
                error = GatewayError("transport", "transport", "The model Gateway request failed.")
            except (ValueError, KeyError, IndexError, TypeError, AttributeError):
                raise invalid() from None
            except GatewayError as exc:
                error = exc
            if started or attempt == self.config.max_retries or not self.retryable(error):
                raise error from None
            await asyncio.sleep(0.25 * 2**attempt)
