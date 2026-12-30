"""Build reusable Data Bank document versions outside question requests."""

import asyncio
import logging
import time
from collections import OrderedDict
from contextlib import suppress
from dataclasses import dataclass

from lunar_ai.common.studio.errors import ServiceError as VectorError
from lunar_ai.errors import AIServiceError
from lunar_ai.integrations.studio.embeddings import validate_vectors
from lunar_ai.schemas.studio.retrieval import PROTOCOL, Chunk, IndexRequest

_log = logging.getLogger(__name__)
_BUILD_WORKERS = 2
_MAX_PENDING = 32
_MAX_PENDING_BYTES = 48 * 1024 * 1024
_MAX_STATUS = 1024
_READY_SECONDS = 1800
_RENEW_BEFORE_SECONDS = 600
_RETRY_SECONDS = 15
_BUILD_TIMEOUT = 900
_PRUNE_INTERVAL = 300
_BUILD_ERROR_CODES = frozenset(
    {
        "embedding-failed",
        "invalid-embeddings",
        "invalid-vector-index",
        "vector-dimensions-mismatch",
        "vector-store-failed",
        "vector-store-timeout",
    }
)


@dataclass(frozen=True)
class VectorDocument:
    storage_id: str
    title: str
    parts: list[tuple[Chunk, str]]
    input_bytes: int


class _BuildFailure(Exception):
    def __init__(self, phase: str, error: Exception):
        super().__init__(phase)
        self.phase = phase
        self.error = error


class DataBankVectorIndex:
    def __init__(self, embeddings, vectors, *, embed_documents=None):
        self.embed_documents = embed_documents if embed_documents is not None else embeddings.embed
        self.vectors = vectors
        self.queue: asyncio.Queue[tuple[VectorDocument, int]] = asyncio.Queue(maxsize=_MAX_PENDING)
        self.pending: set[str] = set()
        self.building: set[str] = set()
        self.retrying: set[str] = set()
        self.pending_bytes = 0
        self.status: OrderedDict[str, tuple[bool, float]] = OrderedDict()
        self.worker: asyncio.Task | None = None
        self.next_prune = time.monotonic()
        self.closed = False

    def ready_versions(self, documents, *, renew=False):
        """Queue uncertain versions locally and return the versions usable now."""
        now = time.monotonic()
        ready_until = now + (_RENEW_BEFORE_SECONDS if renew else 0)
        ready = []
        for document in documents:
            storage_id = document.storage_id
            state = self.status.get(storage_id)
            if state is not None and state[1] > now:
                self.status.move_to_end(storage_id)
                if not state[0]:
                    continue
                if state[1] > ready_until:
                    ready.append(storage_id)
                    continue
            if (
                self.closed
                or storage_id in self.pending
                or len(self.pending) >= _MAX_PENDING
                or self.pending_bytes + document.input_bytes > _MAX_PENDING_BYTES
            ):
                continue
            self.pending.add(storage_id)
            self.pending_bytes += document.input_bytes
            self.queue.put_nowait((document, 0))
        if self.pending and self.worker is None and not self.closed:
            self.worker = asyncio.create_task(self._work())
        return ready

    def preindex_status(self, documents):
        """Enqueue missing versions and describe the actual state of unfinished work."""
        ready = self.ready_versions(documents, renew=True)
        if ready and len(ready) == len(documents):
            return "ready"

        now = time.monotonic()
        deferred = False
        building = False
        for document in documents:
            storage_id = document.storage_id
            if storage_id in self.pending:
                building = building or storage_id in self.building
                continue
            state = self.status.get(storage_id)
            if state is not None and state[1] > now:
                if not state[0]:
                    return "failed"
                if state[1] > now + _RENEW_BEFORE_SECONDS:
                    continue
            deferred = True
        if deferred:
            return "deferred"
        return "building" if building else "queued"

    def fallback_reason(self, documents):
        """Explain why the requested versions were unavailable at the last lookup."""
        now = time.monotonic()
        deferred = False
        for document in documents:
            storage_id = document.storage_id
            state = self.status.get(storage_id)
            if storage_id in self.retrying or (
                state is not None and state[1] > now and not state[0]
            ):
                return "vector-index-build-failed"
            if storage_id not in self.pending and (state is None or state[1] <= now):
                deferred = True
        return "vector-index-deferred" if deferred else "vector-index-pending"

    def recheck(self, storage_ids):
        for storage_id in storage_ids:
            self.status.pop(storage_id, None)

    async def _build(self, document):
        storage_id = document.storage_id
        phase = "reuse"
        try:
            async with asyncio.timeout(_BUILD_TIMEOUT):
                if await self.vectors.reuse(storage_id, len(document.parts)):
                    return
                phase = "embedding"
                values = await self.embed_documents(
                    [
                        f"{document.title}\n{section}\n{chunk.text}"
                        for chunk, section in document.parts
                    ]
                )
                vectors = validate_vectors(values, len(document.parts))
                phase = "publish"
                request = IndexRequest.model_validate(
                    {
                        "protocolVersion": PROTOCOL,
                        "conversationId": "data-bank",
                        "documentId": storage_id,
                        "baseVersion": {"generation": 0, "revision": 0},
                        "chunks": [chunk.model_dump(by_alias=True) for chunk, _ in document.parts],
                    }
                )
                await self.vectors.stage(storage_id, request, vectors)
        except Exception as error:
            raise _BuildFailure(phase, error) from error

    async def _work(self):
        async with asyncio.TaskGroup() as group:
            for _ in range(_BUILD_WORKERS):
                group.create_task(self._consume())

    async def _consume(self):
        while True:
            document, attempt = await self.queue.get()
            retry = False
            try:
                self.building.add(document.storage_id)
                try:
                    await self._build(document)
                finally:
                    self.building.remove(document.storage_id)
            except _BuildFailure as failure:
                error = failure.error
                code = error.code if isinstance(error, AIServiceError) else None
                cause = None if isinstance(error, TimeoutError) else error.__cause__
                # A failed or interrupted stage is never accepted as a ready version.
                _log.warning(
                    "Data Bank vector build failed (phase=%s, error=%s, cause=%s)",
                    failure.phase,
                    code if code in _BUILD_ERROR_CODES else type(error).__name__,
                    type(cause).__name__ if cause is not None else "none",
                )
                if attempt == 0 and isinstance(error, (VectorError, AIServiceError, TimeoutError)):
                    # Retry at the tail so other versions can become usable first.
                    self.retrying.add(document.storage_id)
                    if self.queue.empty():
                        await asyncio.sleep(0.25)
                    self.queue.put_nowait((document, 1))
                    retry = True
                else:
                    self.status[document.storage_id] = (False, time.monotonic() + _RETRY_SECONDS)
            else:
                self.status[document.storage_id] = (True, time.monotonic() + _READY_SECONDS)
            finally:
                if not retry:
                    self.pending.remove(document.storage_id)
                    self.retrying.discard(document.storage_id)
                    self.pending_bytes -= document.input_bytes
                self.queue.task_done()
            if retry:
                continue
            self.status.move_to_end(document.storage_id)
            if len(self.status) > _MAX_STATUS:
                self.status.popitem(last=False)
            now = time.monotonic()
            if now >= self.next_prune and (
                not self.pending or now - self.next_prune >= _PRUNE_INTERVAL
            ):
                self.next_prune = now + _PRUNE_INTERVAL
                try:
                    async with asyncio.timeout(5):
                        await self.vectors.prune_expired()
                except Exception as error:
                    _log.warning("Data Bank vector cleanup failed (%s)", type(error).__name__)

    async def wait_for_indexing(self):
        await self.queue.join()

    async def aclose(self):
        self.closed = True
        if self.worker is not None:
            self.worker.cancel()
            with suppress(asyncio.CancelledError):
                await self.worker
            self.worker = None
        while not self.queue.empty():
            self.queue.get_nowait()
            self.queue.task_done()
        self.pending.clear()
        self.retrying.clear()
        self.pending_bytes = 0
