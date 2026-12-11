"""Publish authorized document indexes; AI owns embeddings, vectors and ranking."""

import asyncio

from lunar_ai.client import AIClient
from lunar_ai.errors import AIServiceError
from lunar_ai.services.studio.retrieval import content_digest, index_id, owner_key

from lunar_api.common.studio.errors import ServiceError, stale_index
from lunar_api.schemas.studio.retrieval import PROTOCOL, IndexRequest, SearchRequest


class RemoteRetrieval:
    id = "qdrant-bm25-rrf"

    def __init__(self, storage, scope: str, *, client: AIClient | None = None):
        self.storage, self.scope = storage, scope
        self.client = client or AIClient(timeout=600)
        self.locks = [asyncio.Lock() for _ in range(64)]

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

    async def _call(self, operation, payload, *, client=None):
        try:
            client = client or await self._bound_client()
            return await client.call(operation, {"scope": self.scope, **payload})
        except AIServiceError as error:
            status = 502 if error.status == 401 else error.status
            raise ServiceError(status, error.code, error.message) from None

    async def index(self, request: IndexRequest) -> dict:
        owner, identity = owner_key(request), index_id(request)
        async with self.locks[int(owner[:8], 16) % len(self.locks)]:
            digest = await asyncio.to_thread(content_digest, request)
            published = await asyncio.to_thread(self.storage.publication, identity)
            if published and published["content_digest"] != digest:
                raise ServiceError(
                    409, "retrieval-version-conflict", "This version has different chunks."
                )
            client = await self._bound_client()
            description = await self._call("retrieval.describe", {}, client=client)
            namespace = description["namespace"]
            if not published or published["namespace"] != namespace:
                expected = await asyncio.to_thread(self.storage.active_storage_id, owner)
                staged = await self._call(
                    "retrieval.stage", {"request": request.model_dump(by_alias=True)}, client=client
                )
                if staged["namespace"] != namespace or staged["contentDigest"] != digest:
                    raise ServiceError(
                        409,
                        "retrieval-configuration-changed",
                        "AI retrieval configuration changed; retry indexing.",
                    )
                await asyncio.to_thread(
                    self.storage.publish,
                    owner,
                    identity,
                    digest,
                    staged["storageId"],
                    len(request.chunks),
                    namespace,
                    expected,
                )
        return {
            "protocolVersion": PROTOCOL,
            "indexId": identity,
            "baseVersion": request.base_version.model_dump(),
            "chunkCount": len(request.chunks),
        }

    async def search(self, request: SearchRequest) -> dict:
        identity = index_id(request)
        publication = await asyncio.to_thread(self.storage.publication, identity)
        if not publication:
            raise stale_index()
        result = await self._call(
            "retrieval.search",
            {
                "request": request.model_dump(by_alias=True),
                "publication": publication,
            },
        )
        # Recheck API-owned publication after AI I/O: a replaced version must never leak.
        current = await asyncio.to_thread(self.storage.publication, identity)
        if not current or current["storage_id"] != publication["storage_id"]:
            raise stale_index()
        return result
