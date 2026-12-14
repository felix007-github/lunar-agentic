"""Studio run storage must remain responsive and consistent under cancellation."""

import asyncio
import json
import threading
from pathlib import Path

import httpx
import pytest
from lunar_ai.services.studio.gateway.provider import GatewayProvider

from lunar_api.common.studio.errors import ServiceError
from lunar_api.repositories.studio.chat import LocalChatStore
from lunar_api.runtime.studio.config import Settings
from lunar_api.services.studio.chat import ChatService
from lunar_api.services.studio.execution import StudioExecution
from tests.database import RunStore, Store
from tests.factories import studio_app
from tests.studio.fakes import StreamingModel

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


def studio_turn(tmp_path):
    documents = Store(tmp_path)
    document = documents.save_html_document("doc.html", b"<html><body>Beta</body></html>")["id"]
    runs = RunStore(documents.database)
    return documents, runs, {**BODY, "documentId": document}


def result_provider(decision):
    response = (
        {"kind": "replace_selection", "replacementText": "Gamma", "summary": "Change Beta"}
        if decision
        else {"kind": "message", "message": "Finished reply"}
    )
    return GatewayProvider(StreamingModel(json.dumps(response)))


@pytest.mark.anyio
@pytest.mark.parametrize("decision", [None, "accepted", "rejected"])
async def test_disconnect_commits_history_and_run_together(tmp_path, monkeypatch, decision):
    documents, runs, request = studio_turn(tmp_path)
    document, turn = request["documentId"], "turn"
    chat = ChatService(LocalChatStore(documents))
    await chat.begin(document, turn, request["instruction"])

    entered, release = threading.Event(), threading.Event()
    save = documents.save_chat_message

    def paused_save(case, message, **options):
        result = save(case, message, **options)
        if message == turn + "-assistant":
            entered.set()
            assert release.wait(5)
        return result

    monkeypatch.setattr(documents, "save_chat_message", paused_save)
    provider = result_provider(decision)
    work = asyncio.create_task(StudioExecution(runs).execute(request, turn, chat, provider))
    try:
        assert await asyncio.to_thread(entered.wait, 3)
        work.cancel()
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(asyncio.shield(work), 0.02)
        assert await chat.store.get(document, turn + "-assistant") is None
    finally:
        release.set()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(work, 5)

    reopened_runs = RunStore(documents.database)
    await asyncio.to_thread(reopened_runs.interrupt_running)
    run_id = runs.run_id(document, turn)
    snapshot = await asyncio.to_thread(reopened_runs.get, run_id)
    reopened_chat = ChatService(LocalChatStore(documents))
    assistant = await reopened_chat.store.get(document, turn + "-assistant")
    assert assistant["status"] == ("pending" if decision else "complete")
    assert (await reopened_chat.require_user(document, turn))["status"] == "complete"
    assert snapshot["status"] == ("waiting_for_user" if decision else "completed")
    result = await StudioExecution(reopened_runs).execute(request, turn, reopened_chat, provider)
    assert len(provider.client.requests) == 1
    if decision:
        proposal = result["proposal"]["proposalId"]
        assert (
            snapshot["artifacts"][0]["id"] == proposal == assistant["metadata_json"]["proposalId"]
        )
        outcome = {"outcome": decision, "proposalId": proposal}
        assert await asyncio.to_thread(reopened_runs.decision, document, turn, outcome) == (
            run_id,
            False,
        )
        await reopened_chat.report(document, turn, outcome)
        await asyncio.to_thread(reopened_runs.finish_decision, run_id)
        assert (await asyncio.to_thread(reopened_runs.get, run_id))["artifacts"][0][
            "status"
        ] == decision


@pytest.mark.anyio
async def test_failed_history_write_rolls_back_pending_proposal_and_run(tmp_path, monkeypatch):
    documents, runs, request = studio_turn(tmp_path)
    document, turn = request["documentId"], "turn"
    chat = ChatService(LocalChatStore(documents))
    await chat.begin(document, turn, request["instruction"])
    save = documents.save_chat_message

    def failing_save(case, identity, **options):
        if identity == turn + "-user" and options.get("connection") is not None:
            raise OSError("simulate failure after the assistant row was written")
        return save(case, identity, **options)

    monkeypatch.setattr(documents, "save_chat_message", failing_save)
    with pytest.raises(ServiceError) as failure:
        await StudioExecution(runs).execute(request, turn, chat, result_provider("accepted"))
    assert failure.value.code == "chat-storage-unavailable"
    assistant = await chat.store.get(document, turn + "-assistant")
    assert assistant["status"] == "error" and "proposalId" not in assistant["metadata_json"]
    snapshot = await asyncio.to_thread(runs.get, runs.run_id(document, turn))
    assert snapshot["status"] == "failed" and snapshot["artifacts"] == []


@pytest.mark.anyio
async def test_proposal_cannot_commit_chat_history_after_another_step_fails(tmp_path):
    documents, runs, request = studio_turn(tmp_path)
    document, turn = request["documentId"], "turn"
    request_id = request["requestId"]
    chat = ChatService(LocalChatStore(documents))
    await chat.begin(document, turn, request["instruction"])
    await asyncio.to_thread(runs.reserve, request, turn)
    await asyncio.to_thread(runs.reserve, {**request, "requestId": "failing-step"}, turn)
    await asyncio.to_thread(
        runs.finish, "failing-step", error=ServiceError(502, "model-failed", "Model failed.")
    )
    result = await result_provider("accepted").respond(request)
    with pytest.raises(ServiceError) as failure:
        await chat.finish(request, turn, result, runs=runs)
    assert (failure.value.status, failure.value.code) == (409, "run-conflict")
    assert await chat.store.get(document, turn + "-assistant") is None
    assert (await chat.require_user(document, turn))["status"] == "pending"
    snapshot = await asyncio.to_thread(runs.get, runs.run_id(document, turn))
    assert snapshot["status"] == "failed" and snapshot["artifacts"] == []
    assert snapshot["steps"][0]["id"] == request_id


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
