import asyncio

import pytest

from lunar_api.studio.core.errors import ServiceError
from lunar_api.studio.infrastructure.lexical import LexicalIndex, edit_distance, tokenize
from lunar_api.studio.infrastructure.storage import RetrievalStorage
from lunar_api.studio.schemas.retrieval import Chunk
from lunar_api.studio.services.retrieval import HybridRetrieval, content_digest, index_id, owner_key


class SemanticEmbeddings:
    def __init__(self):
        self.calls = 0

    async def embed(self, texts):
        self.calls += 1
        return [
            [1, 0] if any(word in text.lower() for word in ("licence", "撤销")) else [0, 1]
            for text in texts
        ]


class MemoryVectors:
    def __init__(self):
        self.staged = {}
        self.fail_write = False

    async def stage(self, storage_id, request, vectors):
        self.staged[storage_id] = (request.chunks, vectors)
        if self.fail_write:
            raise ServiceError(502, "vector-store-failed", "Simulated interrupted write")

    async def load(self, storage_id):
        return self.staged[storage_id][0]

    async def search(self, storage_id, vector, limit):
        chunks, vectors = self.staged[storage_id]
        scores = [
            (sum(a * b for a, b in zip(vector, value, strict=True)), chunk.chunk_id)
            for chunk, value in zip(chunks, vectors, strict=True)
        ]
        return [chunk_id for _, chunk_id in sorted(scores, key=lambda item: (-item[0], item[1]))][
            :limit
        ]


def service(tmp_path, vectors=None, embeddings=None):
    return HybridRetrieval(
        embeddings or SemanticEmbeddings(),
        vectors or MemoryVectors(),
        RetrievalStorage(tmp_path / "retrieval.db"),
        "fixture-model",
    )


def test_hybrid_ranking_reuses_publication_and_survives_restart(
    tmp_path, index_request, search_request
):
    async def scenario():
        current = service(tmp_path)
        first = await current.index(index_request)
        assert await current.index(index_request) == first
        assert current.embeddings.calls == 1
        result = await current.search(search_request)
        assert result["hits"][0]["chunkId"] == "retrieval-chunk-2"
        assert result["hits"][0]["lexicalRank"] == 1
        assert "text" not in result["hits"][0]
        restarted = service(tmp_path, vectors=current.vectors)
        assert (await restarted.search(search_request))["hits"] == result["hits"]
        chinese = search_request.model_copy(update={"instruction": "找到可以撤销许可证的条款"})
        assert (await current.search(chinese))["hits"][0]["chunkId"] == "retrieval-chunk-1"

    asyncio.run(scenario())


def test_failed_staging_keeps_old_index_and_success_expires_old_version(
    tmp_path, index_request, search_request
):
    async def scenario():
        current = service(tmp_path)
        await current.index(index_request)
        updated = index_request.model_copy(
            update={"base_version": index_request.base_version.model_copy(update={"revision": 8})}
        )
        current.vectors.fail_write = True
        with pytest.raises(ServiceError):
            await current.index(updated)
        assert current.storage.publication(index_id(updated)) is None
        assert (await current.search(search_request))["hits"]
        current.vectors.fail_write = False
        await current.index(updated)
        with pytest.raises(ServiceError) as failure:
            await current.search(search_request)
        assert failure.value.status == 409

    asyncio.run(scenario())


def test_same_version_changed_content_is_rejected(tmp_path, index_request):
    async def scenario():
        current = service(tmp_path)
        await current.index(index_request)
        changed = index_request.model_copy(update={"chunks": index_request.chunks[:1]})
        with pytest.raises(ServiceError) as failure:
            await current.index(changed)
        assert failure.value.code == "retrieval-version-conflict"
        assert current.embeddings.calls == 1

    asyncio.run(scenario())


def test_concurrent_identical_index_requests_do_not_duplicate_embedding(tmp_path, index_request):
    async def scenario():
        current = service(tmp_path)
        results = await asyncio.gather(*(current.index(index_request) for _ in range(6)))
        assert len({result["indexId"] for result in results}) == 1
        assert current.embeddings.calls == 1

    asyncio.run(scenario())


def test_model_change_requires_reindex_and_incomplete_vectors_are_rejected(
    tmp_path, index_request, search_request
):
    async def scenario():
        current = service(tmp_path)
        await current.index(index_request)
        current.namespace = "new-model"
        with pytest.raises(ServiceError):
            await current.search(search_request)
        await current.index(index_request)
        current.vectors.load = lambda storage_id: asyncio.sleep(0, result=[])
        with pytest.raises(ServiceError) as failure:
            await current.search(search_request)
        assert failure.value.code == "incomplete-vector-index"

    asyncio.run(scenario())


def test_publication_compare_and_swap_protects_other_instances(tmp_path, index_request):
    storage = RetrievalStorage(tmp_path / "retrieval.db")
    args = (owner_key(index_request), index_id(index_request), content_digest(index_request))
    storage.publish(*args, "first", 3, "model", None)
    with pytest.raises(ServiceError) as failure:
        storage.publish(*args, "late", 3, "model", None)
    assert failure.value.code == "retrieval-publish-conflict"
    assert storage.publication(index_id(index_request))["storage_id"] == "first"


def test_lexical_unicode_legal_numbers_and_han_bigrams():
    assert "116" in tokenize("Ｓｅｃｔｉｏｎ １１６")
    assert "许可" in tokenize("撤销许可证")
    chunks = [
        Chunk.model_validate({"chunkId": key, "tagName": "p", "text": text})
        for key, text in (("one", "Section 116 appeal"), ("two", "Section 117 licence"))
    ]
    assert LexicalIndex(chunks).search("116 appeal", 1) == ["one"]
    assert LexicalIndex(chunks).search("appe", 1) == ["one"]
    assert LexicalIndex(chunks).search("appeel", 1) == ["one"]


def test_fuzzy_distance_is_bounded_for_long_document_tokens():
    assert edit_distance("a" * 2000 + "b", "a" * 2000 + "c", 1) == 1
    assert edit_distance("appeal", "appeel", 1) == 1
    assert edit_distance("appeal", "appeals", 1) == 1
    assert edit_distance("appeal", "unrelated", 1) is None
