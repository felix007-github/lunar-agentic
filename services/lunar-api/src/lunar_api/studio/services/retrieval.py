import asyncio
import hashlib
import json
import logging
import time
import uuid
from collections import OrderedDict

from ..core.errors import ServiceError, stale_index
from ..infrastructure.embeddings import validate_vectors
from ..infrastructure.lexical import LexicalIndex
from ..infrastructure.storage import RetrievalStorage
from ..schemas.retrieval import PROTOCOL, IndexIdentity, IndexRequest, SearchRequest
from .ports import Embeddings, VectorStore

logger = logging.getLogger(__name__)


def owner_key(request: IndexIdentity) -> str:
    return hashlib.sha256(
        (request.conversation_id + "\0" + request.document_id).encode()
    ).hexdigest()


def index_id(request: IndexIdentity) -> str:
    version = request.base_version
    return hashlib.sha256(
        f"{owner_key(request)}\0{version.generation}\0{version.revision}".encode()
    ).hexdigest()


def content_digest(request: IndexRequest) -> str:
    chunks = [chunk.model_dump(by_alias=True) for chunk in request.chunks]
    return hashlib.sha256(json.dumps(chunks, ensure_ascii=False).encode()).hexdigest()


class HybridRetrieval:
    id = "qdrant-bm25-rrf"

    def __init__(
        self,
        embeddings: Embeddings,
        vectors: VectorStore,
        storage: RetrievalStorage,
        namespace: str,
    ):
        self.embeddings, self.vectors, self.storage = embeddings, vectors, storage
        self.namespace = namespace
        self.locks = [asyncio.Lock() for _ in range(64)]
        self.lexical_cache = OrderedDict()

    async def index(self, request: IndexRequest) -> dict:
        started = time.perf_counter()
        owner, identity = owner_key(request), index_id(request)
        async with self.locks[int(owner[:8], 16) % len(self.locks)]:
            digest = await asyncio.to_thread(content_digest, request)
            published = await asyncio.to_thread(self.storage.publication, identity)
            if published and published["content_digest"] != digest:
                raise ServiceError(
                    409, "retrieval-version-conflict", "This version has different chunks."
                )
            if not published or published["namespace"] != self.namespace:
                expected = await asyncio.to_thread(self.storage.active_storage_id, owner)
                embedding_started = time.perf_counter()
                vectors = validate_vectors(
                    await self.embeddings.embed([chunk.text for chunk in request.chunks]),
                    len(request.chunks),
                )
                embedding_ms = (time.perf_counter() - embedding_started) * 1000
                staging = uuid.uuid4().hex
                write_started = time.perf_counter()
                # Nothing deletes the previously published index during this write.
                await self.vectors.stage(staging, request, vectors)
                await asyncio.to_thread(
                    self.storage.publish,
                    owner,
                    identity,
                    digest,
                    staging,
                    len(request.chunks),
                    self.namespace,
                    expected,
                )
                logger.info(
                    "retrieval_index index_id=%s chunks=%d embedding_ms=%.1f "
                    "write_ms=%.1f total_ms=%.1f",
                    identity,
                    len(request.chunks),
                    embedding_ms,
                    (time.perf_counter() - write_started) * 1000,
                    (time.perf_counter() - started) * 1000,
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
        if not publication or publication["namespace"] != self.namespace:
            raise stale_index()
        staging = publication["storage_id"]
        cached = self.lexical_cache.get(staging)
        if cached is None:
            chunks = await self.vectors.load(staging)
            if len(chunks) != publication["chunk_count"] or len(
                {c.chunk_id for c in chunks}
            ) != len(chunks):
                raise ServiceError(
                    502, "incomplete-vector-index", "The stored index is incomplete."
                )
            cached = (
                {chunk.chunk_id for chunk in chunks},
                await asyncio.to_thread(LexicalIndex, chunks),
            )
            self.lexical_cache[staging] = cached
            while len(self.lexical_cache) > 4:
                self.lexical_cache.popitem(last=False)
        self.lexical_cache.move_to_end(staging)
        vector = (validate_vectors(await self.embeddings.embed([request.instruction]), 1))[0]
        pool = min(500, max(50, request.limit * 4))
        dense, lexical = await asyncio.gather(
            self.vectors.search(staging, vector, pool),
            asyncio.to_thread(cached[1].search, request.instruction, pool),
        )
        fused = {}
        for field, ids in (("denseRank", dense), ("lexicalRank", lexical)):
            for rank, chunk_id in enumerate(dict.fromkeys(ids), 1):
                if chunk_id not in cached[0]:
                    continue
                hit = fused.setdefault(chunk_id, {"chunkId": chunk_id, "score": 0.0})
                hit["score"] += 1 / (60 + rank)
                hit[field] = rank
        # A version published while this search ran must not return stale candidates.
        current = await asyncio.to_thread(self.storage.publication, identity)
        if not current or current["storage_id"] != staging:
            raise stale_index()
        hits = sorted(fused.values(), key=lambda hit: (-hit["score"], hit["chunkId"]))[
            : request.limit
        ]
        return {
            "protocolVersion": PROTOCOL,
            "indexId": identity,
            "baseVersion": request.base_version.model_dump(),
            "hits": [{**hit, "rank": rank} for rank, hit in enumerate(hits, 1)],
        }
