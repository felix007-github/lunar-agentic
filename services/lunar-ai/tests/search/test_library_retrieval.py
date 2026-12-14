import asyncio
import copy
import json

import pytest

from lunar_ai.common.retrieval import reciprocal_rank_fusion
from lunar_ai.errors import AIServiceError
from lunar_ai.services.search.library_answers import answer_library_question
from lunar_ai.services.search.library_retrieval import DataBankRetrieval


def document(identity="policy", text="Employees may take fifteen days of annual vacation."):
    return {
        "itemId": identity,
        "title": "Employee handbook",
        "revision": "version-1",
        "documentType": "business",
        "blocks": [{"id": "b000001", "text": text, "section": "Leave"}],
    }


class Embeddings:
    def __init__(self):
        self.batches = []

    async def embed(self, texts):
        self.batches.append(texts)
        return [[float("vacation" in text or "休假" in text), 1.0] for text in texts]


class Vectors:
    def __init__(self):
        self.stages, self.deleted, self.entries = [], [], {}
        self.fail_stage = self.fail_search = False

    async def stage(self, storage_id, request, values):
        self.stages.append(storage_id)
        self.entries[storage_id] = request.chunks
        if self.fail_stage:
            raise AIServiceError(502, "fixture-stage-failed", "Stage failed")

    async def search(self, storage_id, value, limit):
        if self.fail_search:
            raise AIServiceError(502, "fixture-search-failed", "Search failed")
        return ["unknown-provider-id", *(chunk.chunk_id for chunk in self.entries[storage_id])]

    async def delete(self, storage_id):
        self.deleted.append(storage_id)
        self.entries.pop(storage_id, None)


def test_long_blocks_keep_exact_offsets_and_revision_locations():
    async def scenario():
        original = document(text="休假政策：" + "每位员工按制度申请年假。" * 400)
        result = await DataBankRetrieval().retrieve("shared", [original], "年假", limit=50)
        assert result["mode"] == "lexical"
        assert result["chunkCount"] > 1
        assert result["hits"]
        for hit in result["hits"]:
            assert hit["blockIds"] == ["b000001"]
            assert hit["revision"] == original["revision"]
            assert (
                hit["text"] == original["blocks"][0]["text"][hit["startOffset"] : hit["endOffset"]]
            )

    asyncio.run(scenario())


def test_hybrid_reuses_same_snapshot_then_replaces_and_deletes_old_vectors():
    async def scenario():
        embeddings, vectors = Embeddings(), Vectors()
        engine = DataBankRetrieval(embeddings, vectors, "test-embedding-namespace")
        first = await engine.retrieve("shared", [document()], "休假")
        assert first["mode"] == "hybrid"
        assert first["hits"][0]["itemId"] == "policy"
        assert "denseRank" in first["hits"][0]
        assert "lexicalRank" not in first["hits"][0]
        second = await engine.retrieve("shared", [document()], "vacation")
        assert first["indexId"] == second["indexId"]
        assert len(vectors.stages) == 1
        changed = document(text="Annual vacation is now twenty days.")
        changed["revision"] = "version-2"
        third = await engine.retrieve("shared", [changed], "vacation")
        assert third["indexId"] != first["indexId"]
        assert all(hit["revision"] == "version-2" for hit in third["hits"])
        assert first["indexId"] in vectors.deleted
        empty = await engine.retrieve("shared", [], "vacation")
        assert empty["hits"] == []
        assert third["indexId"] in vectors.deleted

    asyncio.run(scenario())


def test_scopes_and_content_are_part_of_index_identity_and_cache_eviction_is_bounded():
    async def scenario():
        vectors = Vectors()
        engine = DataBankRetrieval(Embeddings(), vectors, cache_size=1)
        first = await engine.retrieve("actor-one", [document()], "vacation")
        second = await engine.retrieve("actor-two", [document()], "vacation")
        assert first["indexId"] != second["indexId"]
        assert first["indexId"] in vectors.deleted
        assert len(engine.cache) == 1
        assert len(vectors.entries) == 1

    asyncio.run(scenario())


def test_failed_staging_cleans_only_new_snapshot_and_does_not_publish_it():
    async def scenario():
        vectors = Vectors()
        vectors.fail_stage = True
        engine = DataBankRetrieval(Embeddings(), vectors)
        with pytest.raises(AIServiceError, match="Stage failed"):
            await engine.retrieve("shared", [document()], "vacation")
        assert vectors.deleted == vectors.stages
        assert not vectors.entries
        assert not engine.cache
        vectors.fail_stage = False
        result = await engine.retrieve("shared", [document()], "vacation")
        vectors.fail_search = True
        with pytest.raises(AIServiceError, match="Search failed"):
            await engine.retrieve("shared", [document()], "vacation")
        assert result["mode"] == "hybrid"

    asyncio.run(scenario())


def test_cancelled_staging_cleans_its_derived_points():
    async def scenario():
        started = asyncio.Event()

        class BlockingVectors(Vectors):
            async def stage(self, storage_id, request, values):
                await super().stage(storage_id, request, values)
                started.set()
                await asyncio.Event().wait()

        vectors = BlockingVectors()
        engine = DataBankRetrieval(Embeddings(), vectors)
        task = asyncio.create_task(engine.retrieve("shared", [document()], "vacation"))
        await started.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert vectors.deleted == vectors.stages
        assert not vectors.entries

    asyncio.run(scenario())


def test_failed_eviction_blocks_new_stages_until_cleanup_recovers():
    async def scenario():
        class FailingDelete(Vectors):
            broken = False

            async def delete(self, storage_id):
                if self.broken:
                    raise AIServiceError(502, "fixture-delete-failed", "Delete failed")
                await super().delete(storage_id)

        vectors = FailingDelete()
        engine = DataBankRetrieval(Embeddings(), vectors, cache_size=1)
        first = await engine.retrieve("actor-one", [document()], "vacation")
        vectors.broken = True
        for scope in ("actor-two", "actor-three"):
            with pytest.raises(AIServiceError, match="Delete failed"):
                await engine.retrieve(scope, [document()], "vacation")
        assert len(vectors.stages) == len(engine.cache) == 1
        vectors.broken = False
        recovered = await engine.retrieve("actor-one", [document()], "vacation")
        assert recovered["hits"]
        assert first["indexId"] in vectors.deleted
        assert len(engine.cache) == len(vectors.entries) == 1

    asyncio.run(scenario())


def test_concurrent_eviction_waits_for_inflight_snapshot_search():
    async def scenario():
        searching, release = asyncio.Event(), asyncio.Event()

        class BlockingSearch(Vectors):
            async def search(self, storage_id, value, limit):
                if not searching.is_set():
                    searching.set()
                    await release.wait()
                    assert storage_id not in self.deleted
                return await super().search(storage_id, value, limit)

        vectors = BlockingSearch()
        engine = DataBankRetrieval(Embeddings(), vectors, cache_size=1)
        first = asyncio.create_task(engine.retrieve("one", [document()], "vacation"))
        await searching.wait()
        second = asyncio.create_task(engine.retrieve("two", [document()], "vacation"))
        await asyncio.sleep(0)
        assert len(vectors.stages) == 1
        release.set()
        a, b = await asyncio.gather(first, second)
        assert a["hits"] and b["hits"]
        assert a["indexId"] in vectors.deleted

    asyncio.run(scenario())


def test_cached_snapshot_allows_concurrent_vector_searches():
    async def scenario():
        searching, concurrent, release = asyncio.Event(), asyncio.Event(), asyncio.Event()

        class BlockingSearch(Vectors):
            active = 0
            block = False

            async def search(self, storage_id, value, limit):
                if self.block:
                    self.active += 1
                    searching.set()
                    if self.active == 2:
                        concurrent.set()
                    try:
                        await release.wait()
                    finally:
                        self.active -= 1
                return await super().search(storage_id, value, limit)

        vectors = BlockingSearch()
        engine = DataBankRetrieval(Embeddings(), vectors)
        initial = await engine.retrieve("shared", [document()], "vacation")
        vectors.block = True
        jobs = [asyncio.create_task(engine.retrieve("shared", [document()], "vacation"))]
        try:
            await asyncio.wait_for(searching.wait(), 2)
            jobs.append(asyncio.create_task(engine.retrieve("shared", [document()], "vacation")))
            await asyncio.wait_for(concurrent.wait(), 2)
        finally:
            release.set()
            results = await asyncio.gather(*jobs)
        assert results == [initial, initial]
        assert vectors.stages == [initial["indexId"]]

    asyncio.run(scenario())


@pytest.mark.parametrize("mutation", ["duplicate-document", "duplicate-block", "unknown-field"])
def test_invalid_snapshot_is_rejected_before_embedding(mutation):
    async def scenario():
        embeddings, vectors = Embeddings(), Vectors()
        documents = [document()]
        if mutation == "duplicate-document":
            documents.append(copy.deepcopy(documents[0]))
        elif mutation == "duplicate-block":
            documents[0]["blocks"].append(copy.deepcopy(documents[0]["blocks"][0]))
        else:
            documents[0]["endpoint"] = "http://not-allowed.test"
        with pytest.raises(AIServiceError) as failure:
            await DataBankRetrieval(embeddings, vectors).retrieve("shared", documents, "vacation")
        assert failure.value.status == 422
        assert embeddings.batches == []

    asyncio.run(scenario())


def test_shared_rrf_deduplicates_and_rejects_unknown_provider_ids():
    result = reciprocal_rank_fusion(["b", "b", "alien"], ["a", "b"], {"a", "b"})
    assert [hit["chunkId"] for hit in result] == ["b", "a"]
    assert result[0]["score"] == 1 / 61 + 1 / 62


def test_grounded_answer_uses_exact_source_and_no_evidence_skips_model():
    async def scenario():
        retrieval = await DataBankRetrieval().retrieve("shared", [document()], "vacation")
        hit = retrieval["hits"][0]
        calls = []

        async def complete(messages):
            calls.append(messages)
            return json.dumps(
                {
                    "answer": "The policy grants fifteen days.",
                    "citations": [
                        {"chunkId": hit["chunkId"], "quote": "fifteen days of annual vacation"}
                    ],
                }
            )

        result = await answer_library_question("How much leave?", retrieval, complete)
        assert result["sources"][0]["blockIds"] == ["b000001"]
        assert result["sources"][0]["revision"] == "version-1"
        assert result["evaluation"]["semanticFaithfulness"] is None
        retrieval["hits"] = []
        declined = await answer_library_question("How much leave?", retrieval, complete)
        assert declined["evaluation"]["abstained"]
        assert len(calls) == 1

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "invalid", ["unknown-chunk", "invented-quote", "short-quote", "extra-field"]
)
def test_invented_citations_are_rejected(invalid):
    async def scenario():
        retrieval = await DataBankRetrieval().retrieve("shared", [document()], "vacation")
        citation = {
            "chunkId": retrieval["hits"][0]["chunkId"],
            "quote": "fifteen days of annual vacation",
        }
        if invalid == "unknown-chunk":
            citation["chunkId"] = "0" * 32
        elif invalid == "invented-quote":
            citation["quote"] = "thirty days of annual vacation"
        elif invalid == "short-quote":
            citation["quote"] = "days"
        else:
            citation["itemId"] = "forged"

        async def complete(_messages):
            return json.dumps({"answer": "Unsupported answer.", "citations": [citation]})

        with pytest.raises(AIServiceError) as failure:
            await answer_library_question("How much leave?", retrieval, complete)
        assert failure.value.code == "invalid-library-answer"

    asyncio.run(scenario())
