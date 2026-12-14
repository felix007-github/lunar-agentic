import asyncio
import time

import pytest

from lunar_api.common.studio.errors import ServiceError
from lunar_api.services.studio.uploads import UploadManager
from tests.studio.unit.test_retrieval import service


def test_ordered_idempotent_uploads_commit_once_and_publish_progress(tmp_path, contract):
    async def scenario():
        retrieval = service(tmp_path)
        manager = UploadManager(retrieval)
        body = contract["indexRequest"]
        start = manager.start(
            {key: value for key, value in body.items() if key != "chunks"} | {"totalChunks": 3}
        )
        identity = start["uploadId"]
        events = manager.events(identity)
        assert (await anext(events))["phase"] == "receiving"
        batch = {"sequence": 0, "chunks": body["chunks"][:2]}
        assert manager.append(identity, batch)["receivedChunks"] == 2
        assert manager.append(identity, batch)["receivedChunks"] == 2
        with pytest.raises(ServiceError):
            manager.append(identity, {"sequence": 0, "chunks": body["chunks"][2:]})
        with pytest.raises(ServiceError):
            await manager.commit(identity)
        manager.append(identity, {"sequence": 1, "chunks": body["chunks"][2:]})
        first, second = await asyncio.gather(manager.commit(identity), manager.commit(identity))
        assert first == second and first["chunkCount"] == 3 and retrieval.embeddings.calls == 1
        assert await manager.commit(identity) == first
        state = await anext(events)
        assert state["phase"] == "complete" and state["receivedChunks"] == 3
        session = manager.sessions[identity]
        assert {"chunks", "ids", "hashes"}.isdisjoint(session) and session["task"] is None
        await events.aclose()
        await manager.close()

    asyncio.run(scenario())


def test_expired_uploads_duplicate_chunks_and_unconfigured_service(tmp_path, contract):
    body = contract["indexRequest"]
    manager = UploadManager(service(tmp_path))
    start = manager.start(
        {key: value for key, value in body.items() if key != "chunks"} | {"totalChunks": 3}
    )
    identity = start["uploadId"]
    with pytest.raises(ServiceError):
        manager.append(identity, {"sequence": 0, "chunks": [body["chunks"][0]] * 2})
    manager.sessions[identity]["updated"] = time.monotonic() - 1000
    with pytest.raises(ServiceError) as failure:
        manager.get(identity)
    assert failure.value.status == 404
    with pytest.raises(ServiceError) as failure:
        UploadManager(None).start({})
    assert failure.value.status == 503


def test_failed_upload_releases_content_and_replays_same_error(contract):
    class Retrieval:
        calls = 0

        async def index(self, request):
            self.calls += 1
            raise ServiceError(503, "model-unavailable", "Embedding unavailable.")

    async def scenario():
        retrieval = Retrieval()
        manager = UploadManager(retrieval)
        body = contract["indexRequest"]
        identity = manager.start(
            {key: value for key, value in body.items() if key != "chunks"} | {"totalChunks": 3}
        )["uploadId"]
        events = manager.events(identity)
        assert (await anext(events))["phase"] == "receiving"
        manager.append(identity, {"sequence": 0, "chunks": body["chunks"]})
        for _ in range(2):
            with pytest.raises(ServiceError) as failure:
                await manager.commit(identity)
            assert (failure.value.status, failure.value.code) == (503, "model-unavailable")
        assert retrieval.calls == 1
        state = await anext(events)
        assert (state["phase"], state["receivedChunks"], state["message"]) == (
            "failed",
            3,
            "Embedding unavailable.",
        )
        session = manager.sessions[identity]
        assert {"chunks", "ids", "hashes"}.isdisjoint(session) and session["task"] is None
        await events.aclose()
        await manager.close()

    asyncio.run(scenario())


def test_idle_upload_expires_and_closes_existing_progress_stream(contract):
    async def scenario():
        manager = UploadManager(object(), ttl=0.02)
        body = contract["indexRequest"]
        identity = manager.start(
            {key: value for key, value in body.items() if key != "chunks"} | {"totalChunks": 3}
        )["uploadId"]
        session = manager.sessions[identity]
        events = manager.events(identity)
        assert (await anext(events))["phase"] == "receiving"
        manager.append(identity, {"sequence": 0, "chunks": body["chunks"][:1]})
        assert (await anext(events))["receivedChunks"] == 1
        with pytest.raises(ServiceError) as failure:
            await asyncio.wait_for(anext(events), 2)
        assert failure.value.status == 404
        assert identity not in manager.sessions and {"chunks", "ids", "hashes"}.isdisjoint(session)
        assert manager.expiry_timer is None and not session["listeners"]
        await manager.close()

    asyncio.run(scenario())


def test_expiry_does_not_interrupt_indexing_and_shutdown_releases_upload(contract):
    async def scenario():
        entered = asyncio.Event()

        class Retrieval:
            async def index(self, request):
                entered.set()
                await asyncio.Event().wait()

        manager = UploadManager(Retrieval(), ttl=0.02)
        body = contract["indexRequest"]
        identity = manager.start(
            {key: value for key, value in body.items() if key != "chunks"} | {"totalChunks": 3}
        )["uploadId"]
        manager.append(identity, {"sequence": 0, "chunks": body["chunks"]})
        work = asyncio.create_task(manager.commit(identity))
        try:
            await asyncio.wait_for(entered.wait(), 2)
            await asyncio.sleep(0.06)
            assert manager.get(identity)["phase"] == "indexing" and not work.done()
        finally:
            await manager.close()
        with pytest.raises(asyncio.CancelledError):
            await work
        assert not manager.sessions and manager.expiry_timer is None

    asyncio.run(scenario())
