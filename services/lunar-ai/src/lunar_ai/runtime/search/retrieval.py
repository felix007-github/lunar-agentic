"""Data Bank derived resources are independent of private Studio collections."""

import hashlib
import time

from lunar_ai.integrations.studio.embeddings import CachedEmbeddings
from lunar_ai.integrations.studio.qdrant import QdrantVectorStore, storage_filter
from lunar_ai.runtime.studio.retrieval import DerivedCache
from lunar_ai.services.search.library_retrieval import DataBankRetrieval


class DataBankVectors(QdrantVectorStore):
    async def stage(self, storage_id, request, vectors):
        await super().stage(storage_id, request, vectors)
        # Expiration also reclaims interrupted workers' derived snapshots after
        # restart. A live cached corpus expires sooner and is staged again.
        await self._send(
            "POST",
            "/points/payload?wait=true",
            {"payload": {"expiresAt": time.time() + 3600}, "filter": storage_filter(storage_id)},
        )
        await self._send(
            "POST",
            "/points/delete?wait=true",
            {"filter": {"must": [{"key": "expiresAt", "range": {"lt": time.time()}}]}},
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
            update={"qdrant_collection": settings.qdrant_collection[:180] + "__data_bank_" + suffix}
        )
        embeddings = CachedEmbeddings(scoped, context.client, DerivedCache())
        vectors = DataBankVectors(scoped, context.client)
        engine = DataBankRetrieval(embeddings, vectors, namespace)
    context.data_bank_retrieval = engine
    return engine


def retrieve_payload(payload, _context):
    from lunar_ai.services.search.library_retrieval import validate_request

    return validate_request(payload)


async def retrieve(request, context):
    return await retrieval_engine(context).retrieve(
        request.scope,
        [document.model_dump(by_alias=True) for document in request.documents],
        request.query,
        request.limit,
    )
