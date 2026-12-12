"""Studio run storage must remain responsive and consistent under cancellation."""

import asyncio
import json
import threading
from pathlib import Path

import httpx
import pytest

from lunar_api.common.studio.errors import ServiceError
from lunar_api.runtime.studio.config import Settings
from lunar_api.services.studio.execution import StudioExecution
from tests.database import RunStore
from tests.factories import studio_app

BODY = json.loads((Path(__file__).parents[1] / "fixtures/edit-v1.json").read_text("utf-8"))[
    "createRequest"
]


@pytest.mark.anyio
@pytest.mark.parametrize("previous_status", [None, "running", "completed"])
async def test_disconnect_during_reservation_preserves_request_ownership(
    tmp_path, monkeypatch, previous_status
):
    store = RunStore(tmp_path)
    identifier = store.run_id(BODY["documentId"], request_id=BODY["requestId"])
    saved = {"kind": "message", "message": "Previous reply"}
    before = None
    if previous_status:
        store.reserve(BODY)
        if previous_status == "completed":
            store.finish(BODY["requestId"], result=saved)
        before = store.get(identifier)

    entered, release = threading.Event(), threading.Event()
    original_reserve = store.reserve
    loop_thread = threading.get_ident()

    def paused_reserve(*args):
        assert threading.get_ident() != loop_thread
        entered.set()
        assert release.wait(5)
        return original_reserve(*args)

    class Provider:
        async def respond(self, *_args):
            pytest.fail("A disconnected request must not start generation")

    monkeypatch.setattr(store, "reserve", paused_reserve)
    work = asyncio.create_task(StudioExecution(store).execute(BODY, None, None, Provider()))
    try:
        assert await asyncio.to_thread(entered.wait, 3)
        work.cancel()
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(asyncio.shield(work), 0.02)
    finally:
        release.set()
        (outcome,) = await asyncio.wait_for(asyncio.gather(work, return_exceptions=True), 5)
    assert isinstance(outcome, asyncio.CancelledError)

    if previous_status:
        assert store.get(identifier) == before
        if previous_status == "completed":
            assert original_reserve(BODY) == (identifier, saved)
    else:
        snapshot = store.get(identifier)
        assert snapshot["status"] == "cancelled"
        assert [step["status"] for step in snapshot["steps"]] == ["cancelled"]
        with pytest.raises(ServiceError) as replay:
            original_reserve(BODY)
        assert (replay.value.status, replay.value.code) == (499, "request-cancelled")


@pytest.mark.anyio
async def test_waiting_for_run_list_does_not_block_other_requests(tmp_path, monkeypatch):
    store = RunStore(tmp_path)
    app = studio_app(
        Settings(_env_file=None, data_dir=tmp_path, ai_provider="none", retrieval_provider="none"),
        database=store.database,
        run_store=store,
    )
    entered = threading.Event()
    original_list = store.list
    loop_thread = threading.get_ident()

    def waiting_list(document=None):
        assert threading.get_ident() != loop_thread
        entered.set()
        return original_list(document)

    monkeypatch.setattr(store, "list", waiting_list)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://studio.test"
        ) as client,
    ):
        pending = None
        try:
            with store.transaction():
                pending = asyncio.create_task(client.get("/api/ai-editor/runs"))
                assert await asyncio.to_thread(entered.wait, 3)
                response = await asyncio.wait_for(client.get("/openapi.json"), 3)
                assert response.status_code == 200
                assert not pending.done()
        finally:
            if pending is not None:
                response = await asyncio.wait_for(pending, 5)
        assert response.json() == {"items": []}
