import asyncio
import hashlib
import math
from contextlib import nullcontext
from urllib.parse import quote

import httpx

from lunar_ai.common.studio.errors import ServiceError
from lunar_ai.runtime.studio.config import Settings


def validate_vectors(value: object, count: int) -> list[list[float]]:
    if not isinstance(value, list) or len(value) != count:
        raise ServiceError(502, "invalid-embeddings", "Embedding batch has an invalid count.")
    dimensions = None
    for vector in value:
        if (
            not isinstance(vector, list)
            or not vector
            or any(
                isinstance(item, bool)
                or not isinstance(item, (int, float))
                or not math.isfinite(item)
                for item in vector
            )
        ):
            raise ServiceError(502, "invalid-embeddings", "Embedding vectors are invalid.")
        dimensions = dimensions or len(vector)
        if len(vector) != dimensions:
            raise ServiceError(502, "invalid-embeddings", "Embedding dimensions are inconsistent.")
    return value


class CachedEmbeddings:
    def __init__(self, settings: Settings, client: httpx.AsyncClient, storage):
        self.settings = settings
        self.client = client
        self.storage = storage
        self.namespace = settings.embedding_namespace
        # Shared across index and search requests, not one semaphore per document.
        self.capacity = asyncio.Semaphore(settings.ai_embedding_concurrency)
        # A large background document cannot take the slot reserved for question embeddings.
        self.background_capacity = asyncio.Semaphore(max(1, settings.ai_embedding_concurrency - 1))

    async def embed(self, texts: list[str], *, background=False) -> list[list[float]]:
        if not texts:
            return []
        hashes = [hashlib.sha256(text.encode()).hexdigest() for text in texts]
        if not background and len(hashes) == 1:
            # Only an explicitly non-blocking cache may run on the event loop.
            lookup = getattr(self.storage, "try_get_embedding", None)
            if lookup is not None:
                vector = lookup(self.namespace, hashes[0])
                if vector is not None:
                    return validate_vectors([vector], 1)
        unique = dict(zip(hashes, texts, strict=True))
        cached = await asyncio.to_thread(self.storage.get_embeddings, self.namespace, list(unique))
        missing = [(key, text) for key, text in unique.items() if key not in cached]
        size = self.settings.ai_embedding_batch_size
        batches = iter(range(0, len(missing), size))

        async def worker() -> None:
            for offset in batches:
                batch = missing[offset : offset + size]
                vectors = await self._request([text for _, text in batch], background=background)
                entries = dict(zip((key for key, _ in batch), vectors, strict=True))
                await asyncio.to_thread(self.storage.put_embeddings, self.namespace, entries)
                cached.update(entries)

        workers = [
            asyncio.create_task(worker())
            for _ in range(
                min(self.settings.ai_embedding_concurrency, math.ceil(len(missing) / size))
            )
        ]
        try:
            await asyncio.gather(*workers)
        except BaseException:
            for task in workers:
                task.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
            raise
        return validate_vectors([cached[key] for key in hashes], len(texts))

    async def _request(self, texts: list[str], *, background=False) -> list[list[float]]:
        settings = self.settings
        endpoint = str(settings.ai_embedding_endpoint).rstrip("/")
        key = settings.ai_embedding_api_key
        headers = {"Authorization": f"Bearer {key.get_secret_value()}"} if key else {}
        if settings.ai_embedding_provider == "model-serving":
            endpoint += f"/v1/embeddings/{quote(settings.ai_embedding_model, safe='')}"
            payload = {"texts": texts}
        else:
            endpoint += "/embeddings"
            payload = {
                "model": settings.ai_embedding_model,
                "input": texts,
                "encoding_format": "float",
            }
        background_slot = self.background_capacity if background else nullcontext()
        for attempt in range(settings.ai_embedding_max_retries + 1):
            try:
                async with background_slot, self.capacity:
                    response = await self.client.post(
                        endpoint,
                        json=payload,
                        headers=headers,
                        timeout=settings.ai_embedding_timeout_ms / 1000,
                    )
                if response.status_code in (408, 429) or response.status_code >= 500:
                    raise httpx.TransportError("Retryable embedding response")
                if response.is_error:
                    raise ServiceError(
                        502, "embedding-failed", "Embedding provider rejected the request."
                    )
                value = response.json()
                if settings.ai_embedding_provider == "model-serving":
                    return validate_vectors(value.get("vectors"), len(texts))
                items = value["data"]
                if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
                    raise ValueError("Invalid embedding data")
                indices = [item["index"] for item in items]
                if any(type(index) is not int for index in indices) or sorted(indices) != list(
                    range(len(texts))
                ):
                    raise ValueError("Invalid embedding indices")
                return validate_vectors(
                    [item["embedding"] for item in sorted(items, key=lambda item: item["index"])],
                    len(texts),
                )
            except httpx.TransportError as exc:
                if attempt == settings.ai_embedding_max_retries:
                    raise ServiceError(
                        502, "embedding-failed", "Embedding provider request failed."
                    ) from exc
                await asyncio.sleep(0.25 * 2**attempt)
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                raise ServiceError(
                    502, "invalid-embeddings", "Embedding provider response is invalid."
                ) from exc
        raise AssertionError("Unreachable retry state")
