"""Versioned retrieval over API-authorized Data Bank snapshots only."""

import asyncio
import hashlib
import json
import re
import time
from collections import OrderedDict, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Annotated, Literal

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from lunar_ai.common.retrieval import reciprocal_rank_fusion
from lunar_ai.common.search.citations import EVIDENCE_CHUNK_TEXT_LIMIT, is_table_row_block
from lunar_ai.common.search.recovery import comparison_query_parts, recovery_evidence_groups
from lunar_ai.common.studio.text import clip
from lunar_ai.errors import AIServiceError
from lunar_ai.integrations.studio.embeddings import validate_vectors
from lunar_ai.schemas.studio.retrieval import TAG_NAME_LIMIT, Chunk
from lunar_ai.services.search.library_vectors import DataBankVectorIndex, VectorDocument
from lunar_ai.services.search.payment_retrieval import supplement_payment_sections
from lunar_ai.services.studio.lexical import LexicalIndex, tokenize

MAX_DOCUMENTS = 4_000
MAX_TEXT = 24 * 1024 * 1024
MAX_BLOCK_TEXT = 2_000_000
MAX_CHUNKS = 50000
CACHE_SECONDS = 1800
# One bounded budget for query embedding plus vector lookup. Typical warm
# remote lookups can take close to five seconds even when both are healthy.
VECTOR_SEARCH_TIMEOUT = 8
DOCUMENT_INDEX_VERSION = "data-bank-document-v1"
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

    @model_validator(mode="after")
    def bound_table_row(self):
        if is_table_row_block(self.id) and len(self.text) > EVIDENCE_CHUNK_TEXT_LIMIT:
            raise ValueError("Table row exceeds the evidence chunk size")
        return self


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


class LibrarySnapshot(_Wire):
    scope: str = Field(min_length=1, max_length=256)
    library_scope: str | None = Field(
        default=None, alias="libraryScope", min_length=1, max_length=256
    )
    documents: list[LibraryDocument] = Field(max_length=MAX_DOCUMENTS)

    @field_validator("documents", mode="before")
    @classmethod
    def limit_document_count(cls, documents):
        if isinstance(documents, list):
            check_snapshot_capacity(len(documents))
        return documents

    @model_validator(mode="after")
    def bounded_snapshot(self):
        if any(ord(character) < 32 for character in self.scope + (self.library_scope or "")):
            raise ValueError("Invalid retrieval scope")
        if len({document.item_id for document in self.documents}) != len(self.documents):
            raise ValueError("Duplicate document ID")
        check_snapshot_capacity(
            len(self.documents), (len(block.text) for doc in self.documents for block in doc.blocks)
        )
        return self


class RetrieveRequest(LibrarySnapshot):
    query: str = Field(min_length=1, max_length=20000)
    limit: int = Field(default=12, ge=1, le=50)
    strategy: Literal["auto", "hybrid"] = "auto"
    payment_section_recovery: bool = Field(default=False, alias="paymentSectionRecovery")
    lexical_evidence_terms: list[
        Annotated[str, Field(max_length=64, pattern=r"^[a-z]+( [a-z]+)*$")]
    ] = Field(default_factory=list, max_length=8, alias="lexicalEvidenceTerms")

    @field_validator("query")
    @classmethod
    def nonempty_query(cls, query):
        if not query.strip():
            raise ValueError("Empty retrieval query")
        return query


def _validate_payload(model, payload):
    try:
        return model.model_validate(payload)
    except (ValidationError, TypeError, ValueError) as error:
        raise AIServiceError(
            422, "invalid-library-retrieval", "Invalid Data Bank snapshot."
        ) from error


def validate_request(payload) -> RetrieveRequest:
    return _validate_payload(RetrieveRequest, payload)


def validate_preindex(payload) -> LibrarySnapshot:
    return _validate_payload(LibrarySnapshot, payload)


def _digest(value) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def _snapshot_documents(documents):
    return [
        value.model_dump(by_alias=True)
        for value in sorted(documents, key=lambda value: value.item_id)
    ]


def split_documents(documents: list[LibraryDocument]) -> tuple[list[Chunk], dict[str, dict]]:
    """Split inside original blocks so every hit retains an exact source location."""
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=EVIDENCE_CHUNK_TEXT_LIMIT,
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
            table_row = is_table_row_block(block.id)
            if table_row:
                parts = [(block.text, 0)]
            else:
                source = Document(page_content=block.text, metadata={"blockId": block.id})
                parts = [
                    (part.page_content, part.metadata["start_index"])
                    for part in splitter.split_documents([source])
                ]
            for text, offset in parts:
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
                if table_row:
                    metadata[identity]["tableRow"] = True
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
    versions: list[VectorDocument]


@dataclass(frozen=True)
class _DenseResult:
    hits: list[str]
    fallback_reason: str | None = None
    pending_chunks: frozenset[str] = frozenset()
    vector_fallback_reason: str | None = None


def _vector_documents(namespace, library_scope, snapshot, chunks, metadata):
    parts = defaultdict(list)
    for chunk in chunks:
        source = metadata[chunk.chunk_id]
        parts[source["itemId"]].append((chunk, source["section"]))
    versions = []
    for document in snapshot:
        entries = parts.get(document["itemId"])
        if not entries:
            continue
        storage_id = _digest([DOCUMENT_INDEX_VERSION, namespace, library_scope, document])
        title = document["title"]
        overhead = len(title.encode()) + 2
        byte_size = sum(
            overhead + len(section.encode()) + len(chunk.text.encode())
            for chunk, section in entries
        )
        versions.append(VectorDocument(storage_id, title, entries, byte_size))
    return versions


def _keep_in_cutoff(ranked, witness, limit):
    if witness is not None:
        position = next(index for index, hit in enumerate(ranked) if hit["chunkId"] == witness)
        if position >= limit:
            ranked.insert(limit - 1, ranked.pop(position))


def _retain_lexical_evidence(ranked, lexical, metadata, limit, terms, pending_witness=None):
    """Keep exact lexical witnesses in the hybrid cutoff, using original body text."""
    hits = ranked[:limit]
    phrases = [r"\s+".join(map(re.escape, term.split())) for term in terms]
    marker = re.compile(r"\b(?:" + "|".join(phrases) + r")\b", re.IGNORECASE)

    def matching_block(chunk_id):
        source = metadata[chunk_id]
        text = source["text"].strip()
        if (
            text != source["section"].strip()
            and len("".join(text.split())) >= 6
            and marker.search(text)
        ):
            return source["itemId"], source["revision"], source["blockIds"][0]
        return None

    witnesses = {}
    for chunk_id in lexical[:limit]:
        if (block := matching_block(chunk_id)) is not None:
            witnesses.setdefault(block, chunk_id)
            if len(witnesses) == 3:
                break

    hit_blocks = [matching_block(hit["chunkId"]) for hit in hits]
    visible = set(hit_blocks)
    missing = [chunk_id for block, chunk_id in witnesses.items() if block not in visible]
    slots = [index for index, block in enumerate(hit_blocks) if block is None]
    if missing and slots:
        slots.sort(key=lambda index: hits[index]["chunkId"] != pending_witness)
        by_id = {hit["chunkId"]: hit for hit in ranked}
        for index, chunk_id in zip(slots[-len(missing) :], missing, strict=False):
            hits[index] = by_id[chunk_id]
    return hits


def _recovery_witnesses(corpus, query, groups, pool):
    if not groups:
        return {}
    aliases = " ".join(dict.fromkeys(term for group in groups for term in group))
    focused = corpus.lexical.search(f"{query}\n{aliases}", pool)
    candidates = {
        chunk_id: corpus.metadata[chunk_id]["text"].strip()
        for chunk_id in focused
        if corpus.metadata[chunk_id]["text"].strip() != corpus.metadata[chunk_id]["section"].strip()
    }
    witnesses = {}
    for terms in groups:
        phrases = [
            r"(?<![a-z0-9])" + r"\s+".join(map(re.escape, term.split())) + r"(?![a-z0-9])"
            if term.isascii()
            else re.escape(term)
            for term in terms
        ]
        matches = re.compile("|".join(phrases), re.IGNORECASE).search
        for rank, (chunk_id, text) in enumerate(candidates.items(), 1):
            if matches(text):
                witnesses.setdefault(chunk_id, rank)
                break
    return witnesses


def _retain_query_evidence(
    corpus, ranked, query, limit, groups, comparison, pool, pending_witness=None
):
    """Reserve evidence slots for explicit comparisons and bilingual recovery objectives."""
    hits = ranked[:limit]
    recovery = _recovery_witnesses(corpus, query, groups, pool)
    counterparts = {}
    for part in comparison:
        if recovery_evidence_groups(part):
            continue
        terms = {token for token in tokenize(part) if len(token) > 1}
        for rank, chunk_id in enumerate(corpus.lexical.search(part, 12), 1):
            source = corpus.metadata[chunk_id]
            body = source["text"].strip()
            if body != source["section"].strip() and len(terms.intersection(tokenize(body))) >= 2:
                counterparts.setdefault(chunk_id, rank)
                break

    witnesses = counterparts | recovery
    visible = {hit["chunkId"] for hit in hits}
    missing = [chunk_id for chunk_id in witnesses if chunk_id not in visible]
    if not recovery and not missing:
        return hits

    by_id = {
        chunk_id: {"chunkId": chunk_id, "score": 1 / (60 + rank), "lexicalRank": rank}
        for chunk_id, rank in witnesses.items()
    }
    by_id.update((hit["chunkId"], hit) for hit in ranked)
    if recovery:
        # Reserve the comparison side before promoting verified recovery passages.
        # A shared RTO/RPO passage takes one slot. Other hits keep their relative order.
        leading = list(counterparts)
        if comparison and not leading and hits:
            leading.append(hits[0]["chunkId"])
        priority = dict.fromkeys((*leading, *recovery))
        ordered = [by_id[chunk_id] for chunk_id in priority]
        ordered.extend(hit for hit in hits if hit["chunkId"] not in priority)
        if len(priority) < limit:
            _keep_in_cutoff(ordered, pending_witness, limit)
        return ordered[:limit]

    # Keep the first native hit when the cutoff also holds the comparison facets.
    preserve_leading = int(limit > len(witnesses))
    replaceable = [
        index
        for index in range(len(hits) - 1, preserve_leading - 1, -1)
        if hits[index]["chunkId"] not in witnesses
    ]
    replaceable.sort(key=lambda index: hits[index]["chunkId"] == pending_witness)
    missing = missing[: limit - len(hits) + len(replaceable)]
    remove = set(replaceable[: max(0, len(hits) + len(missing) - limit)])
    return [hit for index, hit in enumerate(hits) if index not in remove] + [
        by_id[chunk_id] for chunk_id in missing
    ]


class DataBankRetrieval:
    """Bounded derived indexes; all documents and permissions remain owned by the API.

    The lock is for the local text cache. Vector versions build in a separate queue.
    """

    def __init__(
        self,
        embeddings=None,
        vectors=None,
        namespace="lexical-v1",
        cache_size=4,
        *,
        embed_documents=None,
    ):
        if (embeddings is None) != (vectors is None):
            raise ValueError("Embedding and vector-store adapters must be supplied together")
        if not 1 <= cache_size <= 32:
            raise ValueError("Invalid Data Bank cache size")
        self.embeddings, self.vectors = embeddings, vectors
        self.vector_index = (
            DataBankVectorIndex(embeddings, vectors, embed_documents=embed_documents)
            if vectors is not None
            else None
        )
        self.namespace, self.cache_size = namespace, cache_size
        self.cache = OrderedDict()
        self.lock = asyncio.Lock()

    async def _acquire_corpus(self, scope_key, identity, documents, snapshot, library_scope):
        async with self.lock:
            if scope_key not in self.cache and len(self.cache) >= self.cache_size:
                self.cache.popitem(last=False)
            corpus = self.cache.get(scope_key)
            if (
                corpus is None
                or corpus.identity != identity
                or time.monotonic() - corpus.created > CACHE_SECONDS
            ):
                corpus = await asyncio.to_thread(
                    self._build_corpus, identity, documents, snapshot, library_scope
                )
                self.cache[scope_key] = corpus
            self.cache.move_to_end(scope_key)
            return corpus

    def _prepare_documents(self, documents, snapshot, library_scope):
        chunks, metadata = split_documents(documents)
        versions = (
            _vector_documents(self.namespace, library_scope, snapshot, chunks, metadata)
            if self.vector_index is not None
            else []
        )
        return chunks, metadata, versions

    def _build_corpus(self, identity, documents, snapshot, library_scope):
        chunks, metadata, versions = self._prepare_documents(documents, snapshot, library_scope)
        return _Corpus(identity, chunks, metadata, LexicalIndex(chunks), time.monotonic(), versions)

    def _preindex_versions(self, request):
        return self._prepare_documents(
            request.documents,
            _snapshot_documents(request.documents),
            request.library_scope or request.scope,
        )[2]

    async def preindex(self, request):
        """Queue only document vectors, without building a lexical corpus or running a query."""
        count = len(request.documents)
        if self.vector_index is None:
            return {"status": "disabled", "documentCount": count}
        versions = await asyncio.to_thread(self._preindex_versions, request)
        if not versions:
            return {"status": "empty", "documentCount": count}
        return {"status": self.vector_index.preindex_status(versions), "documentCount": count}

    async def _dense(self, corpus, query, limit):
        if self.vector_index is None:
            return _DenseResult([])
        if not corpus.versions:
            return _DenseResult([], fallback_reason="vector-no-indexable-content")
        versions = self.vector_index.ready_versions(corpus.versions)
        if not versions:
            return _DenseResult(
                [], fallback_reason=self.vector_index.fallback_reason(corpus.versions)
            )

        ready_ids = set(versions)
        unavailable = [
            version for version in corpus.versions if version.storage_id not in ready_ids
        ]
        pending_chunks = frozenset(
            chunk.chunk_id for version in unavailable for chunk, _ in version.parts
        )
        vector_fallback = self.vector_index.fallback_reason(unavailable) if unavailable else None
        phase = "embedding"
        try:
            async with asyncio.timeout(VECTOR_SEARCH_TIMEOUT):
                vector = validate_vectors(await self.embeddings.embed([query]), 1)[0]
                phase = "search"
                dense = await self.vectors.search(versions, vector, limit)
        except TimeoutError:
            return _DenseResult([], fallback_reason=f"vector-{phase}-timeout")
        except AIServiceError:
            return _DenseResult([], fallback_reason=f"vector-{phase}-failed")
        dense = [
            chunk_id
            for chunk_id in dense
            if chunk_id in corpus.metadata and chunk_id not in pending_chunks
        ]
        if not dense:
            self.vector_index.recheck(versions)
            return _DenseResult([], fallback_reason="vector-search-no-matches")
        return _DenseResult(
            dense, pending_chunks=pending_chunks, vector_fallback_reason=vector_fallback
        )

    async def wait_for_indexing(self):
        if self.vector_index is not None:
            await self.vector_index.wait_for_indexing()

    async def aclose(self):
        if self.vector_index is not None:
            await self.vector_index.aclose()

    async def retrieve(
        self,
        scope,
        documents,
        query,
        limit=12,
        *,
        payment_section_recovery=False,
        library_scope=None,
        lexical_evidence_terms=(),
    ):
        request = validate_request(
            {
                "scope": scope,
                "libraryScope": library_scope,
                "documents": documents,
                "query": query,
                "limit": limit,
                "paymentSectionRecovery": payment_section_recovery,
                "lexicalEvidenceTerms": list(lexical_evidence_terms),
            }
        )
        return await self.retrieve_validated(request)

    async def retrieve_validated(self, request: RetrieveRequest):
        """Reuse the validated RPC snapshot without serializing and parsing it again."""
        scope = request.scope
        snapshot = _snapshot_documents(request.documents)
        library_scope = request.library_scope or scope
        identity = await asyncio.to_thread(
            _digest, [scope, library_scope, self.namespace, snapshot]
        )
        corpus = await self._acquire_corpus(
            _digest(scope), identity, request.documents, snapshot, library_scope
        )
        pool = min(500, max(50, request.limit * 4))
        # Both searches use the same authorized corpus. Overlap local ranking
        # with the vector request while holding just one retrieval slot.
        dense_task = asyncio.create_task(self._dense(corpus, request.query, pool))
        try:
            lexical = await asyncio.to_thread(corpus.lexical.search, request.query, pool)
        except BaseException:
            dense_task.cancel()
            await asyncio.gather(dense_task, return_exceptions=True)
            raise
        dense = await dense_task
        mode = "hybrid" if dense.hits else "lexical"
        ranked = reciprocal_rank_fusion(dense.hits, lexical, corpus.metadata)
        pending_witness = None
        if dense.pending_chunks and request.limit > 1:
            # Dual rank votes can crowd out pending evidence that passes the lexical cutoff.
            pending_witness = next(
                (
                    chunk_id
                    for chunk_id in lexical[: request.limit]
                    if chunk_id in dense.pending_chunks
                ),
                None,
            )
            _keep_in_cutoff(ranked, pending_witness, request.limit)
        hits = ranked[: request.limit]
        if request.payment_section_recovery:
            hits = await asyncio.to_thread(
                supplement_payment_sections,
                ranked,
                corpus.metadata,
                request.documents,
                request.limit,
                pending_witness=pending_witness,
            )
        elif mode == "hybrid" and request.lexical_evidence_terms:
            hits = _retain_lexical_evidence(
                ranked,
                lexical,
                corpus.metadata,
                request.limit,
                request.lexical_evidence_terms,
                pending_witness,
            )
        elif not request.lexical_evidence_terms:
            groups = recovery_evidence_groups(request.query)
            comparison = comparison_query_parts(request.query)
            if groups or comparison:
                hits = await asyncio.to_thread(
                    _retain_query_evidence,
                    corpus,
                    ranked,
                    request.query,
                    request.limit,
                    groups,
                    comparison,
                    pool,
                    pending_witness,
                )
        return {
            "mode": mode,
            **({"fallbackReason": dense.fallback_reason} if dense.fallback_reason else {}),
            **(
                {"vectorCoverage": "partial", "vectorFallbackReason": dense.vector_fallback_reason}
                if dense.vector_fallback_reason
                else {}
            ),
            "indexId": identity,
            "namespace": self.namespace,
            "documentCount": len(request.documents),
            "chunkCount": len(corpus.chunks),
            "hits": [
                {**corpus.metadata[value["chunkId"]], **value, "rank": number}
                for number, value in enumerate(hits, 1)
            ],
        }
