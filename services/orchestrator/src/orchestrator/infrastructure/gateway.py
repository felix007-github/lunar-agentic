import asyncio
import json

import httpx

from ..core.errors import ServiceError
from ..core.text import units


class GatewayClient:
    def __init__(self, settings, client: httpx.AsyncClient):
        self.settings, self.client = settings, client

    async def complete(self, messages, on_delta=None):
        settings = self.settings
        if settings.ai_provider != "gateway":
            raise ServiceError(503, "provider-unavailable", "No AI model provider is configured.")
        url = str(settings.ai_gateway_endpoint).rstrip("/") + "/chat/completions"
        payload = {"model": settings.ai_model, "messages": messages, "stream": on_delta is not None}
        headers = {"Authorization": "Bearer " + settings.ai_gateway_tenant_key.get_secret_value()}
        for attempt in range(settings.ai_max_retries + 1):
            started = False
            try:
                async with asyncio.timeout(settings.ai_timeout_ms / 1000):
                    if on_delta is None:
                        response = await self.client.post(
                            url,
                            json=payload,
                            headers=headers,
                            timeout=settings.ai_timeout_ms / 1000,
                        )
                        self.check_status(response)
                        content = response.json()["choices"][0]["message"]["content"]
                        if not isinstance(content, str) or units(content) > 2_000_000:
                            raise ValueError("Invalid model content")
                        return content
                    chunks, total, finished, event = [], 0, False, []
                    async with self.client.stream(
                        "POST",
                        url,
                        json=payload,
                        headers=headers,
                        timeout=settings.ai_timeout_ms / 1000,
                    ) as response:
                        self.check_status(response)
                        started = True
                        async for line in response.aiter_lines():
                            if line.startswith("data:"):
                                event.append(line[5:].lstrip(" "))
                                if sum(map(len, event)) > 2_000_000:
                                    raise ValueError("Oversized model stream event")
                            elif not line and event:
                                data = "\n".join(event)
                                event = []
                                if data == "[DONE]":
                                    break
                                value = json.loads(data)
                                if "error" in value:
                                    raise ValueError("Model stream error")
                                for choice in value.get("choices", []):
                                    if choice.get("index") != 0:
                                        continue
                                    delta = choice.get("delta", {}).get("content")
                                    if delta:
                                        if not isinstance(delta, str):
                                            raise ValueError("Invalid delta")
                                        total += units(delta)
                                        if total > 2_000_000:
                                            raise ValueError("Oversized model response")
                                        chunks.append(delta)
                                        await on_delta(delta)
                                    if choice.get("finish_reason") == "stop":
                                        finished = True
                    if not finished:
                        raise ValueError("Incomplete model stream")
                    return "".join(chunks)
            except (httpx.TransportError, TimeoutError) as exc:
                if started or attempt == settings.ai_max_retries:
                    raise ServiceError(
                        502, "provider-failed", "The AI Gateway request failed."
                    ) from exc
                await asyncio.sleep(0.25 * 2**attempt)
            except (ValueError, KeyError, IndexError, TypeError) as exc:
                raise ServiceError(
                    502, "invalid-provider-response", "The AI model returned an invalid result."
                ) from exc
        raise AssertionError("Unreachable retry state")

    @staticmethod
    def check_status(response):
        if response.status_code in (408, 409, 429) or response.status_code >= 500:
            raise httpx.TransportError("Retryable gateway response")
        if response.is_error:
            raise ServiceError(502, "provider-failed", "The AI Gateway rejected the request.")
