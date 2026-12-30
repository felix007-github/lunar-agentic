import asyncio
import time

import httpx
import pytest

from lunar_ai.errors import AIServiceError
from lunar_ai.schemas.studio.retrieval import Chunk
from lunar_ai.services.search import library_vectors
from lunar_ai.services.search.library_vectors import DataBankVectorIndex, VectorDocument


def _document(storage_id):
    chunk = Chunk.model_validate(
        {"chunkId": f"{storage_id}-chunk", "tagName": "p", "text": "Synthetic vector evidence"}
    )
    return VectorDocument(storage_id, "Synthetic source", [(chunk, "Evidence")], 64)


class _Embeddings:
    async def embed(self, texts):
        return [[1.0, 0.0] for _ in texts]


class _Vectors:
    async def reuse(self, _storage_id, _count):
        return False

    async def prune_expired(self):
        pass


def test_concurrent_builds_report_ready_versions_without_marking_the_batch_ready(monkeypatch):
    monkeypatch.setattr(library_vectors, "_MAX_PENDING", 3)

    async def scenario():
        first, second, third, deferred = map(_document, ("first", "second", "third", "deferred"))
        documents = [first, second, third]
        started = asyncio.Queue()
        releases = {document.storage_id: asyncio.Event() for document in documents}
        active = set()
        peak = 0

        class Vectors(_Vectors):
            async def stage(self, storage_id, _request, _values):
                nonlocal peak
                active.add(storage_id)
                peak = max(peak, len(active))
                started.put_nowait(storage_id)
                try:
                    await releases[storage_id].wait()
                finally:
                    active.remove(storage_id)

        index = DataBankVectorIndex(_Embeddings(), Vectors())
        try:
            assert index.ready_versions([*documents, deferred]) == []
            assert await asyncio.wait_for(started.get(), 1) == "first"
            assert await asyncio.wait_for(started.get(), 1) == "second"
            assert active == {"first", "second"}
            assert started.empty()
            assert index.fallback_reason([deferred]) == "vector-index-deferred"
            assert index.preindex_status([third]) == "queued"
            assert index.preindex_status([first, third]) == "building"
            assert index.preindex_status([first, deferred]) == "deferred"

            releases["first"].set()
            assert await asyncio.wait_for(started.get(), 1) == "third"
            assert index.ready_versions([first]) == ["first"]
            assert index.ready_versions(documents) == ["first"]
            assert index.preindex_status(documents) == "building"
            assert index.fallback_reason(documents) == "vector-index-pending"
            assert peak == 2

            releases["second"].set()
            releases["third"].set()
            await asyncio.wait_for(index.wait_for_indexing(), 1)
            assert index.ready_versions(documents) == ["first", "second", "third"]
            assert index.preindex_status(documents) == "ready"
        finally:
            await index.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("overdue", [False, True])
def test_expiry_sweep_defers_until_queue_drains_or_sweep_is_overdue(overdue):
    async def scenario():
        pruning, release_prune = asyncio.Event(), asyncio.Event()
        second_started, first_staged, release_second = (
            asyncio.Event(),
            asyncio.Event(),
            asyncio.Event(),
        )
        prune_calls = 0

        class Vectors(_Vectors):
            async def stage(self, storage_id, _request, _values):
                if storage_id == "first":
                    await second_started.wait()
                    first_staged.set()
                else:
                    second_started.set()
                    await release_second.wait()

            async def prune_expired(self):
                nonlocal prune_calls
                prune_calls += 1
                pruning.set()
                await release_prune.wait()

        index = DataBankVectorIndex(_Embeddings(), Vectors())
        if overdue:
            index.next_prune -= library_vectors._PRUNE_INTERVAL
        first, second = _document("first"), _document("second")
        try:
            assert index.ready_versions([first, second]) == []
            await asyncio.wait_for(first_staged.wait(), 1)
            if overdue:
                await asyncio.wait_for(pruning.wait(), 1)
                assert index.ready_versions([first, second]) == ["first"]
            else:
                assert not pruning.is_set()
            release_second.set()
            await asyncio.wait_for(pruning.wait(), 1)
            await asyncio.wait_for(index.wait_for_indexing(), 1)
            assert prune_calls == 1
            assert index.ready_versions([first, second]) == ["first", "second"]
        finally:
            release_prune.set()
            await index.aclose()

    asyncio.run(scenario())


def test_capacity_retry_and_failure_cooldown_report_distinct_readiness(monkeypatch, caplog):
    monkeypatch.setattr(library_vectors, "_MAX_PENDING", 2)

    async def scenario():
        retry_started, release = asyncio.Event(), asyncio.Event()
        second_started, release_second = asyncio.Event(), asyncio.Event()
        attempts = []

        class Vectors(_Vectors):
            async def stage(self, storage_id, _request, _values):
                if storage_id == "second":
                    second_started.set()
                    await release_second.wait()
                    return
                attempts.append(storage_id)
                if len(attempts) == 2:
                    retry_started.set()
                    await release.wait()
                raise AIServiceError(502, "vector-store-failed", "provider secret") from (
                    httpx.ReadTimeout("private origin and key")
                )

        index = DataBankVectorIndex(_Embeddings(), Vectors())
        first, second, deferred = map(_document, ("first", "second", "deferred"))
        try:
            assert index.ready_versions([first, second, deferred]) == []
            assert index.fallback_reason([first, second, deferred]) == "vector-index-deferred"
            await asyncio.wait_for(second_started.wait(), 1)
            await asyncio.wait_for(retry_started.wait(), 2)
            assert index.ready_versions([first, second, deferred]) == []
            assert index.fallback_reason([first]) == "vector-index-build-failed"
            assert index.fallback_reason([deferred]) == "vector-index-deferred"
            assert index.preindex_status([first]) == "building"
            release_second.set()
            release.set()
            await asyncio.wait_for(index.wait_for_indexing(), 1)
            assert index.ready_versions([first]) == []
            assert index.fallback_reason([first]) == "vector-index-build-failed"
            assert index.preindex_status([first, second]) == "failed"
            assert index.ready_versions([second]) == ["second"]
            assert attempts == ["first", "first"]
            assert "phase=publish, error=vector-store-failed, cause=ReadTimeout" in caplog.text
            assert "provider secret" not in caplog.text
            assert "private origin and key" not in caplog.text
        finally:
            release.set()
            await index.aclose()

    asyncio.run(scenario())


def test_preindex_renews_a_ready_version_without_hiding_it_from_queries(monkeypatch):
    monkeypatch.setattr(library_vectors, "_MAX_PENDING", 1)

    async def scenario():
        started, release = asyncio.Event(), asyncio.Event()
        requests = []

        class Vectors(_Vectors):
            async def reuse(self, storage_id, _count):
                requests.append(storage_id)
                started.set()
                await release.wait()
                return True

        index = DataBankVectorIndex(_Embeddings(), Vectors())
        first, second = _document("first"), _document("second")
        expiry = time.monotonic() + library_vectors._RENEW_BEFORE_SECONDS // 2
        index.status.update({"first": (True, expiry), "second": (True, expiry)})
        try:
            assert index.ready_versions([first, second], renew=True) == []
            assert index.preindex_status([first]) == "queued"
            assert index.preindex_status([second]) == "deferred"
            await asyncio.wait_for(started.wait(), 1)
            assert index.ready_versions([first, second]) == ["first", "second"]
            assert index.ready_versions([first], renew=True) == []
            assert index.preindex_status([first]) == "building"
            assert len(requests) == 1
            release.set()
            await asyncio.wait_for(index.wait_for_indexing(), 1)
            assert index.ready_versions([first], renew=True) == ["first"]
            assert index.status["first"][1] > expiry
        finally:
            release.set()
            await index.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize(
    ("phase", "code"), [("reuse", "vector-store-failed"), ("embedding", "TimeoutError")]
)
def test_build_diagnostics_keep_the_failed_phase(monkeypatch, caplog, phase, code):
    monkeypatch.setattr(library_vectors, "_BUILD_TIMEOUT", 0.02)

    async def scenario():
        class Vectors(_Vectors):
            async def reuse(self, _storage_id, _count):
                if phase == "reuse":
                    raise AIServiceError(502, "vector-store-failed", "provider secret")
                return False

        class Embeddings:
            async def embed(self, _texts):
                await asyncio.Event().wait()

        index = DataBankVectorIndex(Embeddings(), Vectors())
        documents = [_document("first")]
        try:
            index.ready_versions(documents)
            await asyncio.wait_for(index.wait_for_indexing(), 2)
            assert index.fallback_reason(documents) == "vector-index-build-failed"
            assert f"phase={phase}, error={code}" in caplog.text
            assert "provider secret" not in caplog.text
        finally:
            await index.aclose()

    asyncio.run(scenario())
