"""Data Bank derived resources are independent of private Studio collections."""

import asyncio
import hashlib
import logging
import time
from functools import partial

import httpx

from lunar_ai.common.studio.errors import ServiceError
from lunar_ai.integrations.studio.embeddings import CachedEmbeddings
from lunar_ai.integrations.studio.qdrant import QdrantVectorStore, storage_filter
from lunar_ai.runtime.studio.retrieval import DerivedCache
from lunar_ai.schemas.studio.retrieval import Chunk
from lunar_ai.services.search.library_retrieval import DataBankRetrieval

_VERSION_TTL_SECONDS = 3600
_log = logging.getLogger(__name__)


def _ready_filter(storage_id: str) -> dict:
    selected = storage_filter(storage_id)
    selected["must"].append({"key": "ready", "match": {"value": True}})
    return selected


class DataBankVectors(QdrantVectorStore):
    def __init__(self, settings, client):
        super().__init__(settings, client)
        # Keep an expiry sweep from deleting a version between count and renewal.
        self._expiry_lock = asyncio.Lock()

    async def _send(self, method, path, body=None, *, allow_missing=False):
        try:
            return await super()._send(method, path, body, allow_missing=allow_missing)
        except ServiceError as error:
            if isinstance(error.__cause__, httpx.RemoteProtocolError):
                # Paths are fixed Qdrant operations, without collection names or document IDs.
                _log.warning("Data Bank Qdrant disconnected on %s %s", method, path or "/")
            raise

    def _point_payload(self, storage_id: str, chunk: Chunk, position: int) -> dict:
        return {
            "chunkId": chunk.chunk_id,
            "storageId": storage_id,
            "expiresAt": time.time() + _VERSION_TTL_SECONDS,
            "ready": False,
        }

    async def stage(self, storage_id, request, vectors):
        await super().stage(storage_id, request, vectors)
        # An interrupted stage is never searchable and carries its own expiry.
        async with self._expiry_lock:
            await self._send(
                "POST",
                "/points/payload?wait=true",
                {
                    "payload": {"ready": True, "expiresAt": time.time() + _VERSION_TTL_SECONDS},
                    "filter": storage_filter(storage_id),
                },
            )

    async def reuse(self, storage_id: str, chunk_count: int) -> bool:
        if not chunk_count:
            return False
        ready = _ready_filter(storage_id)
        async with self._expiry_lock:
            result = await self._send(
                "POST", "/points/count", {"filter": ready, "exact": True}, allow_missing=True
            )
            if result is None:
                return False
            if not isinstance(result, dict) or type(result.get("count")) is not int:
                raise ServiceError(502, "invalid-vector-index", "Qdrant point count is invalid.")
            if result["count"] != chunk_count:
                return False
            await self._send(
                "POST",
                "/points/payload?wait=true",
                {
                    "payload": {"expiresAt": time.time() + _VERSION_TTL_SECONDS},
                    "filter": ready,
                },
            )
            return True

    async def search(
        self, storage_ids: str | list[str] | tuple[str, ...], vector: list[float], limit: int
    ) -> list[str]:
        identifiers = [storage_ids] if isinstance(storage_ids, str) else list(storage_ids)
        if not identifiers:
            return []
        payload = {
            "query": vector,
            "filter": {
                "must": [
                    {"key": "storageId", "match": {"any": identifiers}},
                    {"key": "ready", "match": {"value": True}},
                    {"key": "expiresAt", "range": {"gt": time.time()}},
                ]
            },
            "limit": limit,
            "with_payload": ["chunkId"],
            "with_vector": False,
        }
        try:
            result = await self._send("POST", "/points/query", payload, allow_missing=True)
        except ServiceError as error:
            if not isinstance(error.__cause__, httpx.RemoteProtocolError):
                raise
            # An interrupted read-only query can retry within the caller's deadline.
            result = await self._send("POST", "/points/query", payload, allow_missing=True)
        if result is None:
            return []
        try:
            identities = [point["payload"]["chunkId"] for point in result["points"]]
            if any(not isinstance(identity, str) for identity in identities):
                raise ValueError("Invalid chunk IDs")
            return identities
        except (KeyError, TypeError, ValueError) as error:
            raise ServiceError(
                502, "invalid-vector-index", "Qdrant search response is invalid."
            ) from error

    async def prune_expired(self) -> None:
        async with self._expiry_lock:
            await self._send(
                "POST",
                "/points/delete?wait=true",
                {"filter": {"must": [{"key": "expiresAt", "range": {"lte": time.time()}}]}},
                allow_missing=True,
            )


def retrieval_engine(context):
    existing = getattr(context, "data_bank_retrieval", None)
    if existing is not None:
        return existing
    settings = context.settings.studio
    if settings.retrieval_provider == "none":
        engine = DataBankRetrieval()
    else:
        namespace = settings.embedding_namespace
        suffix = hashlib.sha256(namespace.encode()).hexdigest()[:16]
        scoped = settings.model_copy(
            update={
                "qdrant_collection": settings.qdrant_collection[:180]
                + "__data_bank_versions_"
                + suffix
            }
        )
        embeddings = CachedEmbeddings(scoped, context.client, DerivedCache())
        vectors = DataBankVectors(scoped, context.data_bank_vector_client)
        engine = DataBankRetrieval(
            embeddings,
            vectors,
            namespace,
            embed_documents=partial(embeddings.embed, background=True),
        )
    context.data_bank_retrieval = engine
    return engine


def retrieve_payload(payload, _context):
    from lunar_ai.services.search.library_retrieval import validate_request

    return validate_request(payload)


def preindex_payload(payload, _context):
    from lunar_ai.services.search.library_retrieval import validate_preindex

    return validate_preindex(payload)


def pageindex_engine(context):
    from lunar_ai.services.search.pageindex import PageIndexRetrieval

    if context.data_bank_pageindex is None:
        context.data_bank_pageindex = PageIndexRetrieval()
    return context.data_bank_pageindex


async def retrieve(request, context):
    selector_calls = 0
    annotations = {}
    if request.lexical_evidence_terms:
        annotations["lexicalEvidenceTerms"] = request.lexical_evidence_terms

    async def select(messages):
        nonlocal selector_calls
        selector_calls += 1
        return await context.model("search").complete(messages)

    if request.strategy == "auto":
        result = await pageindex_engine(context).retrieve(request, select)
        if result is not None:
            return {**result, **annotations, "_modelCalls": selector_calls}

    options = {"payment_section_recovery": True} if request.payment_section_recovery else {}
    if (library_scope := getattr(request, "library_scope", None)) is not None:
        options["library_scope"] = library_scope
    if request.lexical_evidence_terms:
        options["lexical_evidence_terms"] = request.lexical_evidence_terms
    result = await retrieval_engine(context).retrieve(
        request.scope,
        [document.model_dump(by_alias=True) for document in request.documents],
        request.query,
        request.limit,
        **options,
    )
    if selector_calls:
        annotations["_modelCalls"] = selector_calls
    return {**result, **annotations}
