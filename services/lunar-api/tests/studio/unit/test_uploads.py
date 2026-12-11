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
        assert (await anext(events))["phase"] == "complete"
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
