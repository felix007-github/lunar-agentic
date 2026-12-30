"""Derived retrieval compute. The API supplies and commits publication metadata."""

import re
import threading
from collections import OrderedDict

from pydantic import ValidationError

from lunar_ai.common.studio.errors import ServiceError, stale_index
from lunar_ai.integrations.studio.embeddings import CachedEmbeddings
from lunar_ai.integrations.studio.qdrant import QdrantVectorStore
from lunar_ai.runtime.operation import rpc_operation
from lunar_ai.schemas.studio.retrieval import IndexRequest, SearchRequest
from lunar_ai.services.studio.retrieval import HybridRetrieval, index_id


class DerivedCache:
    """Bounded rebuildable vectors; source documents and publications stay in API."""

    def __init__(self):
        self.entries = OrderedDict()
        self.lock = threading.RLock()

    def try_get_embedding(self, namespace, key):
        """Return an in-memory hit without waiting for a concurrent cache update."""
        if not self.lock.acquire(blocking=False):
            return None
        try:
            return self.entries.get((namespace, key))
        finally:
            self.lock.release()

    def get_embeddings(self, namespace, hashes):
        with self.lock:
            return {
                key: self.entries[namespace, key]
                for key in hashes
                if (namespace, key) in self.entries
            }

    def put_embeddings(self, namespace, entries):
        with self.lock:
            for key, value in entries.items():
                self.entries[namespace, key] = value
                self.entries.move_to_end((namespace, key))
            while len(self.entries) > 4096:
                self.entries.popitem(last=False)


class PublicationSnapshot:
    def __init__(self, publication=None):
        self.value = publication

    def publication(self, identity):
        return self.value if self.value and self.value["index_id"] == identity else None

    def active_storage_id(self, _owner):
        return self.value["storage_id"] if self.value else None

    def publish(self, owner, identity, digest, storage_id, count, namespace, _expected):
        self.value = {
            "owner_key": owner,
            "index_id": identity,
            "content_digest": digest,
            "storage_id": storage_id,
            "chunk_count": count,
            "namespace": namespace,
        }


def _require(payload, key):
    if key not in payload:
        raise ServiceError(422, "invalid-ai-request", f"The {key} field is required.")
    return payload[key]


def _validate_request(payload, model):
    try:
        return model.model_validate(_require(payload, "request"))
    except ValidationError as error:
        raise ServiceError(
            400, "invalid-retrieval-request", "The retrieval request is invalid."
        ) from error


def _validate_scope(payload, context):
    scope = payload.get("scope")
    base = context.settings.studio.qdrant_collection
    if scope != base and not (
        isinstance(scope, str)
        and re.fullmatch(re.escape(base[:200]) + r"__user_[0-9a-f]{32}", scope)
    ):
        raise ServiceError(403, "invalid-retrieval-scope", "The retrieval scope is not authorized.")
    return scope


def _validate_stage(payload, context):
    request = _validate_request(payload, IndexRequest)
    return _validate_scope(payload, context), request


def _validate_search(payload, context):
    request = _validate_request(payload, SearchRequest)
    scope = _validate_scope(payload, context)
    publication = _require(payload, "publication")
    if not isinstance(publication, dict):
        raise ServiceError(
            400, "invalid-retrieval-request", "The retrieval publication is invalid."
        )
    settings = context.settings.studio
    storage_id = publication.get("storage_id")
    if (
        publication.get("index_id") != index_id(request)
        or publication.get("namespace") != settings.embedding_namespace
        or not isinstance(storage_id, str)
        or not re.fullmatch(r"[0-9a-f]{32}", storage_id)
    ):
        raise stale_index()
    chunk_count = publication.get("chunk_count")
    if type(chunk_count) is not int or chunk_count < 0:
        raise ServiceError(
            400, "invalid-retrieval-request", "The retrieval publication is invalid."
        )
    return scope, request, publication


def _resources(scope, context):
    settings = context.settings.studio
    if settings.retrieval_provider != "qdrant":
        raise ServiceError(503, "retrieval-unavailable", "Hybrid retrieval is not configured.")
    if not hasattr(context, "studio_retrieval_cache"):
        context.studio_retrieval_cache = OrderedDict()
        context.studio_embedding_cache = DerivedCache()
    cache = context.studio_retrieval_cache
    if scope not in cache:
        scoped = settings.model_copy(update={"qdrant_collection": scope})
        cache[scope] = (
            CachedEmbeddings(scoped, context.client, context.studio_embedding_cache),
            QdrantVectorStore(scoped, context.client),
            OrderedDict(),
        )
        while len(cache) > 64:
            cache.popitem(last=False)
    cache.move_to_end(scope)
    return settings, cache[scope]


@rpc_operation(_validate_scope)
async def describe(scope, context):
    settings, _ = _resources(scope, context)
    return {"namespace": settings.embedding_namespace}


@rpc_operation(_validate_stage)
async def stage(inputs, context):
    scope, request = inputs
    settings, (embeddings, vectors, lexical_cache) = _resources(scope, context)
    snapshot = PublicationSnapshot()
    engine = HybridRetrieval(embeddings, vectors, snapshot, settings.embedding_namespace)
    engine.lexical_cache = lexical_cache
    await engine.index(request)
    return {
        "storageId": snapshot.value["storage_id"],
        "namespace": snapshot.value["namespace"],
        "contentDigest": snapshot.value["content_digest"],
    }


@rpc_operation(_validate_search)
async def search(inputs, context):
    scope, request, publication = inputs
    settings, (embeddings, vectors, lexical_cache) = _resources(scope, context)
    engine = HybridRetrieval(
        embeddings, vectors, PublicationSnapshot(publication), settings.embedding_namespace
    )
    engine.lexical_cache = lexical_cache
    return await engine.search(request)


def register(operations):
    operations.update(
        {"retrieval.describe": describe, "retrieval.stage": stage, "retrieval.search": search}
    )
