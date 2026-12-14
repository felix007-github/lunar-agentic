"""Versioned retrieval over API-authorized Data Bank snapshots only."""

import asyncio
import hashlib
import json
import time
from collections import OrderedDict
from collections.abc import Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from lunar_ai.common.retrieval import reciprocal_rank_fusion
from lunar_ai.common.studio.text import clip
from lunar_ai.errors import AIServiceError
from lunar_ai.integrations.studio.embeddings import validate_vectors
from lunar_ai.schemas.studio.retrieval import PROTOCOL, TAG_NAME_LIMIT, Chunk, IndexRequest
from lunar_ai.services.studio.lexical import LexicalIndex

MAX_DOCUMENTS = 4_000
MAX_TEXT = 24 * 1024 * 1024
MAX_BLOCK_TEXT = 2_000_000
MAX_CHUNKS = 50000
CACHE_SECONDS = 1800
LIBRARY_CAPACITY_MESSAGE = "本轮资料超出检索容量。请指定资料 ID 或完整名称，缩小资料范围后重试。"


def _snapshot_too_large() -> AIServiceError:
    return AIServiceError(413, "library-snapshot-too-large", LIBRARY_CAPACITY_MESSAGE)


def check_snapshot_capacity(document_count: int, block_lengths: Iterable[int] = ()) -> None:
    if document_count > MAX_DOCUMENTS:
        raise _snapshot_too_large()
    total = 0
    for length in block_lengths:
        total += length
        if length > MAX_BLOCK_TEXT or total > MAX_TEXT:
            raise _snapshot_too_large()


class _Wire(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, populate_by_name=True)


class LibraryBlock(_Wire):
    id: str = Field(min_length=1, max_length=256)
    text: str = Field(max_length=MAX_BLOCK_TEXT)
    section: str = Field(default="", max_length=20000)

    @field_validator("text", mode="before")
    @classmethod
    def limit_text_length(cls, text):
        if isinstance(text, str) and len(text) > MAX_BLOCK_TEXT:
            raise _snapshot_too_large()
        return text


class LibraryDocument(_Wire):
    item_id: str = Field(alias="itemId", min_length=1, max_length=256)
    title: str = Field(min_length=1, max_length=1000)
    revision: str = Field(min_length=1, max_length=512)
    document_type: str | None = Field(default=None, alias="documentType", max_length=80)
    blocks: list[LibraryBlock] = Field(max_length=20000)

    @model_validator(mode="after")
    def unique_blocks(self):
        if len({block.id for block in self.blocks}) != len(self.blocks):
            raise ValueError("Duplicate document block ID")
        return self


class RetrieveRequest(_Wire):
    scope: str = Field(min_length=1, max_length=256)
    documents: list[LibraryDocument] = Field(max_length=MAX_DOCUMENTS)
    query: str = Field(min_length=1, max_length=20000)
    limit: int = Field(default=12, ge=1, le=50)

    @field_validator("documents", mode="before")
    @classmethod
    def limit_document_count(cls, documents):
        if isinstance(documents, list):
            check_snapshot_capacity(len(documents))
        return documents

    @model_validator(mode="after")
    def bounded_snapshot(self):
        if any(ord(character) < 32 for character in self.scope):
            raise ValueError("Invalid retrieval scope")
        if not self.query.strip():
            raise ValueError("Empty retrieval query")
        if len({document.item_id for document in self.documents}) != len(self.documents):
            raise ValueError("Duplicate document ID")
        check_snapshot_capacity(
            len(self.documents), (len(block.text) for doc in self.documents for block in doc.blocks)
        )
        return self


def validate_request(payload) -> RetrieveRequest:
    try:
        return RetrieveRequest.model_validate(payload)
    except (ValidationError, TypeError, ValueError) as error:
        raise AIServiceError(
            422, "invalid-library-retrieval", "Invalid Data Bank snapshot."
        ) from error


def _digest(value) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def split_documents(documents: list[LibraryDocument]) -> tuple[list[Chunk], dict[str, dict]]:
    """Split inside original blocks so every hit retains an exact source location."""
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=1200,
        chunk_overlap=160,
        separators=["\n\n", "\n", "。", "；", "！", "？", ". ", "; ", " ", ""],
        keep_separator="end",
        strip_whitespace=False,
        add_start_index=True,
    )
    chunks, metadata = [], {}
    for document in sorted(documents, key=lambda value: value.item_id):
        tag_name = clip(document.title.strip(), TAG_NAME_LIMIT) or "document"
        for block in document.blocks:
            if not block.text.strip():
                continue
            source = Document(page_content=block.text, metadata={"blockId": block.id})
            for part in splitter.split_documents([source]):
                text, offset = part.page_content, part.metadata["start_index"]
                if not text.strip():
                    continue
                if offset < 0 or block.text[offset : offset + len(text)] != text:
                    raise AIServiceError(500, "library-split-location", "Invalid source location.")
                identity = _digest([document.item_id, document.revision, block.id, offset, text])[
                    :32
                ]
                chunks.append(
                    Chunk.model_validate({"chunkId": identity, "text": text, "tagName": tag_name})
                )
                metadata[identity] = {
                    "chunkId": identity,
                    "itemId": document.item_id,
                    "title": document.title,
                    "revision": document.revision,
                    "documentType": document.document_type,
                    "blockIds": [block.id],
                    "section": block.section,
                    "text": text,
                    "startOffset": offset,
                    "endOffset": offset + len(text),
                }
                if len(chunks) > MAX_CHUNKS:
                    raise AIServiceError(413, "library-index-too-large", LIBRARY_CAPACITY_MESSAGE)
    return chunks, metadata


@dataclass
class _Corpus:
    identity: str
    chunks: list[Chunk]
    metadata: dict[str, dict]
    lexical: LexicalIndex
    created: float
    readers: int = 0
    idle: asyncio.Event = field(default_factory=asyncio.Event)

    async def wait_for_readers(self):
        if self.readers:
            await self.idle.wait()


class DataBankRetrieval:
    """Bounded derived indexes; all documents and permissions remain owned by the API.

    The lock serializes cache changes. Searches use a reader lease so refresh and
    eviction cannot overwrite or delete vectors in use by this worker.
    """

    def __init__(self, embeddings=None, vectors=None, namespace="lexical-v1", cache_size=4):
        if (embeddings is None) != (vectors is None):
            raise ValueError("Embedding and vector-store adapters must be supplied together")
        if not 1 <= cache_size <= 32:
            raise ValueError("Invalid Data Bank cache size")
        self.embeddings, self.vectors = embeddings, vectors
        self.namespace, self.cache_size = namespace, cache_size
        self.cache = OrderedDict()
        self.pending_cleanup = set()
        self.lock = asyncio.Lock()

    async def _discard(self, identity):
        if self.vectors is None:
            return
        self.pending_cleanup.add(identity)
        await self.vectors.delete(identity)
        self.pending_cleanup.remove(identity)

    @asynccontextmanager
    async def _acquire_corpus(self, scope_key, identity, documents):
        async with self.lock:
            # A failed cleanup blocks further staging until it can be retried;
            # repeated provider failures must not grow orphaned vectors or RAM.
            for pending in tuple(self.pending_cleanup):
                await self._discard(pending)
                for key, cached in tuple(self.cache.items()):
                    if cached.identity == pending:
                        self.cache.pop(key)
            if scope_key not in self.cache and len(self.cache) >= self.cache_size:
                _, expired = next(iter(self.cache.items()))
                await expired.wait_for_readers()
                await self._discard(expired.identity)
                self.cache.popitem(last=False)
            corpus = self.cache.get(scope_key)
            if (
                corpus is None
                or corpus.identity != identity
                or time.monotonic() - corpus.created > CACHE_SECONDS
            ):
                if corpus is not None:
                    await corpus.wait_for_readers()
                chunks, metadata = await asyncio.to_thread(split_documents, documents)
                lexical = await asyncio.to_thread(LexicalIndex, chunks)
                if chunks and self.vectors is not None:
                    index_request = IndexRequest.model_validate(
                        {
                            "protocolVersion": PROTOCOL,
                            "conversationId": "data-bank",
                            "documentId": scope_key,
                            "baseVersion": {"generation": 0, "revision": 0},
                            "chunks": [chunk.model_dump(by_alias=True) for chunk in chunks],
                        }
                    )
                    try:
                        values = validate_vectors(
                            await self.embeddings.embed(
                                [
                                    metadata[chunk.chunk_id]["title"]
                                    + "\n"
                                    + metadata[chunk.chunk_id]["section"]
                                    + "\n"
                                    + chunk.text
                                    for chunk in chunks
                                ]
                            ),
                            len(chunks),
                        )
                        await self.vectors.stage(identity, index_request, values)
                    except BaseException:
                        # Failed and cancelled stages cannot remain searchable.
                        if corpus is not None and corpus.identity == identity:
                            self.cache.pop(scope_key, None)
                        await asyncio.shield(self._discard(identity))
                        raise
                replacement = _Corpus(identity, chunks, metadata, lexical, time.monotonic())
                if corpus is not None and corpus.identity != identity and self.vectors is not None:
                    try:
                        await self._discard(corpus.identity)
                    except BaseException:
                        # Keep the previous published corpus and reclaim this
                        # unpublished replacement before another stage is allowed.
                        await asyncio.shield(self._discard(identity))
                        raise
                self.cache[scope_key] = corpus = replacement
            self.cache.move_to_end(scope_key)
            corpus.readers += 1
            corpus.idle.clear()
        try:
            yield corpus
        finally:
            corpus.readers -= 1
            if not corpus.readers:
                corpus.idle.set()

    async def retrieve(self, scope, documents, query, limit=12):
        request = validate_request(
            {"scope": scope, "documents": documents, "query": query, "limit": limit}
        )
        snapshot = [
            value.model_dump(by_alias=True)
            for value in sorted(request.documents, key=lambda value: value.item_id)
        ]
        identity = await asyncio.to_thread(_digest, [scope, self.namespace, snapshot])
        async with self._acquire_corpus(_digest(scope), identity, request.documents) as corpus:
            pool = min(500, max(50, request.limit * 4))
            lexical = await asyncio.to_thread(corpus.lexical.search, request.query, pool)
            dense = []
            if corpus.chunks and self.vectors is not None:
                query_vector = validate_vectors(await self.embeddings.embed([request.query]), 1)[0]
                dense = await self.vectors.search(identity, query_vector, pool)
            hits = reciprocal_rank_fusion(dense, lexical, corpus.metadata)[: request.limit]
            return {
                "mode": "hybrid" if self.vectors is not None else "lexical",
                "indexId": identity,
                "namespace": self.namespace,
                "documentCount": len(request.documents),
                "chunkCount": len(corpus.chunks),
                "hits": [
                    {**corpus.metadata[value["chunkId"]], **value, "rank": number}
                    for number, value in enumerate(hits, 1)
                ],
            }
