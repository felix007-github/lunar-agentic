import asyncio
import uuid
from urllib.parse import quote

import httpx

from lunar_ai.common.studio.errors import ServiceError
from lunar_ai.runtime.studio.config import Settings
from lunar_ai.schemas.studio.retrieval import Chunk, IndexRequest


def storage_filter(storage_id: str) -> dict:
    return {"must": [{"key": "storageId", "match": {"value": storage_id}}]}


class QdrantVectorStore:
    def __init__(self, settings: Settings, client: httpx.AsyncClient):
        self.settings = settings
        self.client = client
        self.root = str(settings.qdrant_url).rstrip("/")
        self.collection = "/collections/" + quote(settings.qdrant_collection, safe="")
        self.dimensions = None
        self.initializing = asyncio.Lock()

    async def _send(self, method: str, path: str, body=None, *, allow_missing=False):
        key = self.settings.qdrant_api_key
        try:
            response = await self.client.request(
                method,
                self.root + self.collection + path,
                json=body,
                headers={"api-key": key.get_secret_value()} if key else {},
                timeout=self.settings.qdrant_timeout_ms / 1000,
            )
            if allow_missing and response.status_code == 404:
                return None
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict) or "result" not in payload:
                raise ValueError("Missing Qdrant result")
            return payload["result"]
        except (httpx.HTTPError, ValueError) as exc:
            raise ServiceError(502, "vector-store-failed", "Qdrant request failed.") from exc

    async def _ensure_collection(self, dimensions: int) -> None:
        async with self.initializing:
            if self.dimensions == dimensions:
                return
            result = await self._send("GET", "", allow_missing=True)
            if result is None:
                try:
                    await self._send(
                        "PUT", "", {"vectors": {"size": dimensions, "distance": "Cosine"}}
                    )
                except ServiceError:
                    # Another instance may have created the collection concurrently.
                    result = await self._send("GET", "")
            if result is not None:
                try:
                    config = result["config"]["params"]["vectors"]
                    if config["size"] != dimensions or config["distance"] != "Cosine":
                        raise ValueError("Incompatible vector configuration")
                except (KeyError, TypeError, ValueError) as exc:
                    raise ServiceError(
                        502,
                        "vector-dimensions-mismatch",
                        "Qdrant collection needs a compatible model.",
                    ) from exc
            await self._send(
                "PUT", "/index?wait=true", {"field_name": "storageId", "field_schema": "keyword"}
            )
            self.dimensions = dimensions

    def _point_payload(self, storage_id: str, chunk: Chunk, position: int) -> dict:
        return {
            **chunk.model_dump(by_alias=True),
            "storageId": storage_id,
            "position": position,
        }

    async def stage(
        self, storage_id: str, request: IndexRequest, vectors: list[list[float]]
    ) -> None:
        await self._ensure_collection(len(vectors[0]))
        for offset in range(0, len(request.chunks), 256):
            points = []
            for position in range(offset, min(offset + 256, len(request.chunks))):
                chunk = request.chunks[position]
                points.append(
                    {
                        "id": str(
                            uuid.uuid5(uuid.NAMESPACE_URL, storage_id + "\0" + chunk.chunk_id)
                        ),
                        "vector": vectors[position],
                        "payload": self._point_payload(storage_id, chunk, position),
                    }
                )
            await self._send("PUT", "/points?wait=true", {"points": points})

    async def load(self, storage_id: str) -> list[Chunk]:
        found = []
        offset = None
        seen_offsets = set()
        while True:
            payload = {
                "filter": storage_filter(storage_id),
                "limit": 256,
                "with_payload": True,
                "with_vector": False,
            }
            if offset is not None:
                payload["offset"] = offset
            result = await self._send("POST", "/points/scroll", payload)
            try:
                for point in result["points"]:
                    chunk = point["payload"]
                    found.append(
                        (
                            chunk["position"],
                            Chunk.model_validate(
                                {key: chunk[key] for key in ("chunkId", "tagName", "text")}
                            ),
                        )
                    )
                offset = result.get("next_page_offset")
                if offset is None:
                    return [chunk for _, chunk in sorted(found, key=lambda item: item[0])]
                if not isinstance(offset, (str, int)) or offset in seen_offsets:
                    raise ValueError("Invalid Qdrant pagination")
                seen_offsets.add(offset)
            except (KeyError, TypeError, ValueError) as exc:
                raise ServiceError(
                    502, "invalid-vector-index", "Stored index data is invalid."
                ) from exc

    async def search(self, storage_id: str, vector: list[float], limit: int) -> list[str]:
        result = await self._send(
            "POST",
            "/points/query",
            {
                "query": vector,
                "filter": storage_filter(storage_id),
                "limit": limit,
                "with_payload": True,
                "with_vector": False,
            },
        )
        return self._search_chunk_ids(result)

    @staticmethod
    def _search_chunk_ids(result) -> list[str]:
        try:
            ids = [point["payload"]["chunkId"] for point in result["points"]]
            if any(not isinstance(chunk_id, str) for chunk_id in ids):
                raise ValueError("Invalid chunk IDs")
            return ids
        except (KeyError, TypeError, ValueError) as exc:
            raise ServiceError(
                502, "invalid-vector-index", "Qdrant search response is invalid."
            ) from exc

    async def delete(self, storage_id: str) -> None:
        """Reclaim only an explicitly selected derived snapshot, never a collection."""
        await self._send(
            "POST",
            "/points/delete?wait=true",
            {"filter": storage_filter(storage_id)},
            allow_missing=True,
        )
