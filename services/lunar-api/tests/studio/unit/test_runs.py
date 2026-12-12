import asyncio
import copy
import json
import logging
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker
from lunar_ai.services.studio.gateway.provider import GatewayProvider

from lunar_api.common.execution_log import LOGGER_NAME
from lunar_api.common.studio.errors import ServiceError
from lunar_api.repositories.studio.chat import LocalChatStore
from lunar_api.repositories.studio.runs import MAX_SNAPSHOT_BYTES, encoded
from lunar_api.runtime.studio.config import Settings
from lunar_api.services.studio.chat import ChatService
from lunar_api.services.studio.execution import StudioExecution
from lunar_api.storage.database import DBConnection
from tests.contract_resources import contract_directory
from tests.database import RunStore, TestClient
from tests.factories import studio_app as create_app
from tests.studio.fakes import MemoryChatStore, StreamingModel

CASES = json.loads((Path(__file__).parents[1] / "fixtures/provider-parity.json").read_text("utf-8"))
BODY = copy.deepcopy(CASES[0]["request"])
SCHEMA = contract_directory("agent-run-v1") / "run.schema.json"
VALIDATOR = Draft202012Validator(
    json.loads(SCHEMA.read_text("utf-8")), format_checker=FormatChecker()
)


def chunk(index, total=2):
    body = copy.deepcopy(next(case["request"] for case in CASES if case["name"] == "summary-map"))
    body.update(requestId=f"map-{index}", summaryChunk={"chunkIndex": index, "totalChunks": total})
    return body


def part(index, total=2):
    return {
        "kind": "summary-chunk",
        "chunkIndex": index,
        "totalChunks": total,
        "overview": f"Part {index}",
        "keyPoints": ["A true saved model result."],
    }


def reduce_request(parts):
    body = copy.deepcopy(
        next(case["request"] for case in CASES if case["name"] == "summary-reduce")
    )
    body["requestId"] = "reduce"
    body["context"]["documentSummaryParts"] = [
        {key: value for key, value in item.items() if key != "kind"} for item in parts
    ]
    return body


def proposal(request):
    return {
        "kind": "proposal",
        "proposal": {
            "proposalId": "saved-summary-proposal",
            "baseVersion": request["baseVersion"],
            "summary": "A real fixture summary",
            "operations": [],
        },
    }


def assert_wire(snapshot):
    VALIDATOR.validate(snapshot)
    assert len(encoded(snapshot).encode()) <= MAX_SNAPSHOT_BYTES
    assert [event["sequence"] for event in snapshot["events"]] == list(
        range(1, len(snapshot["events"]) + 1)
    )


def test_sixty_four_map_steps_keep_full_event_prefix_and_bounded_schema(tmp_path):
    store = RunStore(tmp_path / "run-store")
    identifier = store.begin_turn(BODY["documentId"], "summary-turn", chunk(1)["instruction"])
    for index in range(1, 65):
        request = chunk(index, 64)
        request["context"]["privateHtml"] = "<html>private original document</html>" * 100
        assert store.reserve(request, "summary-turn") == (identifier, None)
    # Actual parallel requests can finish in any order; reduction remains in chunk order.
    for index in reversed(range(1, 65)):
        store.finish(f"map-{index}", part(index, 64))
    request = reduce_request([part(index, 64) for index in range(1, 65)])
    assert store.reserve(request, "summary-turn")[0] == identifier
    store.finish("reduce", proposal(request))
    waiting = store.get(identifier)
    assert waiting["status"] == "waiting_for_user" and len(waiting["steps"]) == 66
    assert "appliedTo" not in waiting["artifacts"][0]["metadata"]
    assert "<html>private original document" not in encoded(waiting)
    assert len(waiting["events"]) > 128
    assert_wire(waiting)
    reopened = RunStore(store.path)
    reopened.interrupt_running()
    assert reopened.get(identifier) == waiting
    decision = {"outcome": "accepted", "proposalId": "saved-summary-proposal"}
    assert reopened.decision(BODY["documentId"], "summary-turn", decision) == (identifier, False)
    reopened.finish_decision(identifier)
    complete = reopened.get(identifier)
    assert complete["status"] == "completed"
    assert complete["artifacts"][0]["metadata"]["appliedTo"] == "editor"
    assert complete["artifacts"][0]["metadata"]["saveStatus"] == "not_recorded"
    assert_wire(complete)


def test_failed_parent_is_sticky_and_restart_closes_late_running_steps(tmp_path, caplog):
    caplog.set_level(logging.INFO, logger=LOGGER_NAME)
    store = RunStore(tmp_path / "run-store")
    identifier = store.begin_turn(BODY["documentId"], "turn", chunk(1)["instruction"])
    for index in range(1, 4):
        store.reserve(chunk(index, 3), "turn")
    store.finish("map-1", error=ServiceError(502, "model-failed", "Model failed"))
    store.finish("map-2", part(2, 3))
    store.interrupt_running()
    snapshot = store.get(identifier)
    assert snapshot["status"] == "failed"
    assert [step["status"] for step in snapshot["steps"]] == [
        "failed",
        "completed",
        "interrupted",
    ]
    with pytest.raises(ServiceError) as rejected:
        store.reserve(reduce_request([part(index, 3) for index in range(1, 4)]), "turn")
    assert rejected.value.status == 409
    assert_wire(snapshot)
    logs = [item.getMessage() for item in caplog.records if item.name == LOGGER_NAME]
    events = [json.loads(item) for item in logs]
    assert {item["runId"] for item in events} == {identifier}
    failed = next(item for item in events if item["event"] == "step.failed")
    assert failed["requestId"] == "map-1" and failed["errorCode"] == "model-failed"
    assert failed["status"] == "failed" and failed["durationMs"] >= 0
    assert events[-1]["event"] == "run.interrupted" and events[-1]["runStatus"] == "failed"
    assert all("Model failed" not in item for item in logs)


def test_complete_generation_and_revision_are_bound_and_forged_reduce_is_rejected(tmp_path):
    store = RunStore(tmp_path / "run-store")
    store.reserve(chunk(1), "turn")
    store.finish("map-1", part(1))
    changed = chunk(2)
    changed["baseVersion"]["generation"] += 1
    with pytest.raises(ServiceError):
        store.reserve(changed, "turn")
    with pytest.raises(ServiceError):
        store.reserve(reduce_request([part(1), part(2)]), "turn")
    store.reserve(chunk(2), "turn")
    store.finish("map-2", part(2))
    forged = reduce_request([part(1), part(2)])
    forged["context"]["documentSummaryParts"][0]["overview"] = "Not the saved result"
    with pytest.raises(ServiceError):
        store.reserve(forged, "turn")


def test_request_idempotence_conflict_and_real_task_cancellation(tmp_path):
    async def scenario():
        store = RunStore(tmp_path / "run-store")
        execution = StudioExecution(store)
        started, release = asyncio.Event(), asyncio.Event()

        class Provider:
            calls = 0

            async def respond(self, request, emit=None):
                self.calls += 1
                started.set()
                await release.wait()
                return {"kind": "message", "message": "Completed"}

        provider = Provider()
        work = asyncio.create_task(execution.execute(BODY, None, None, provider))
        await started.wait()
        with pytest.raises(ServiceError):
            await execution.execute(BODY, None, None, provider)
        release.set()
        result = await work
        assert await execution.execute(BODY, None, None, provider) == result
        assert provider.calls == 1
        with pytest.raises(ServiceError):
            await execution.execute({**BODY, "instruction": "Changed"}, None, None, provider)
        assert provider.calls == 1
        cancelled = {**BODY, "requestId": "cancelled"}
        release.clear()
        started.clear()
        work = asyncio.create_task(execution.execute(cancelled, None, None, provider))
        await started.wait()
        work.cancel()
        with pytest.raises(asyncio.CancelledError):
            await work
        snapshot = store.get(store.run_id(BODY["documentId"], request_id="cancelled"))
        assert snapshot["status"] == "cancelled"
        assert snapshot["steps"][0]["status"] == "cancelled"
        assert_wire(snapshot)

    asyncio.run(scenario())


def test_history_resolves_distinct_runs_in_one_query(tmp_path, monkeypatch):
    store = RunStore(tmp_path / "run-store")
    document = "history-document"
    first = store.begin_turn(document, "first", "First instruction")
    second = store.begin_turn(document, "second", "Second instruction")
    store.begin_turn("different-document", "missing", "Different document")
    page = {
        "items": [
            {"id": "first-user", "metadata_json": {"turnId": "first"}},
            {"id": "first-assistant", "metadata_json": {"turnId": "first"}},
            {"id": "old-message"},
            {"id": "second-user", "metadata_json": {"turnId": "second"}},
            {"id": "missing-user", "metadata_json": {"turnId": "missing"}},
        ],
        "has_more": True,
    }
    original = copy.deepcopy(page)
    queries = []
    execute = DBConnection.execute

    def capture_runs(connection, statement, parameters=None):
        if "FROM runs" in statement:
            queries.append((statement, parameters))
        return execute(connection, statement, parameters)

    monkeypatch.setattr(DBConnection, "execute", capture_runs)
    result = StudioExecution(store).decorate(document, page)

    assert len(queries) == 1
    statement, (identifiers,) = queries[0]
    assert statement.startswith("SELECT id FROM runs")
    assert len(identifiers) == 3
    assert set(identifiers) == {first, second, store.run_id(document, "missing")}
    assert [item["id"] for item in result["items"]] == [item["id"] for item in page["items"]]
    assert [item["metadata_json"].get("runId") for item in result["items"]] == [
        first,
        first,
        None,
        second,
        None,
    ]
    assert result["runId"] == second and result["has_more"] is True
    assert page == original


@pytest.mark.parametrize("decision", ["accepted", "rejected", "obsolete"])
def test_waiting_restart_and_core_failure_retry_keep_one_decision(tmp_path, decision):
    store = RunStore(tmp_path / "run-store")
    chat = MemoryChatStore()
    model = StreamingModel(
        json.dumps(
            {
                "kind": "replace_selection",
                "replacementText": "Gamma",
                "summary": "Change Beta",
            }
        )
    )
    settings = Settings(_env_file=None, data_dir=tmp_path)

    def app():
        return create_app(
            settings,
            provider=GatewayProvider(model),
            chat_service=ChatService(chat),
            run_store=RunStore(store.path),
        )

    endpoint = "/api/ai-editor/documents/document-1"
    with TestClient(app()) as client:
        begun = client.put(endpoint + "/turns/turn", json={"instruction": BODY["instruction"]})
        identifier = begun.json()["runId"]
        response = client.post("/api/ai-editor/chat", json=BODY, headers={"X-Chat-Turn-Id": "turn"})
        assert response.status_code == 200, response.text
        assert response.headers["X-Agent-Run-Id"] == identifier
        result = response.json()
        value = {"outcome": decision, "proposalId": result["proposal"]["proposalId"]}
        chat.fail = True
        assert client.post(endpoint + "/turns/turn/outcome", json=value).status_code == 503
        assert store.get(identifier)["status"] == "waiting_for_user"
        chat.fail = False
    with TestClient(app()) as client:
        assert (
            client.get("/api/ai-editor/runs/" + identifier).json()["status"] == "waiting_for_user"
        )
        for _ in range(2):
            assert client.post(endpoint + "/turns/turn/outcome", json=value).status_code == 200
        conflict = {**value, "outcome": "rejected" if decision != "rejected" else "accepted"}
        assert client.post(endpoint + "/turns/turn/outcome", json=conflict).status_code == 409
        assert (
            client.post("/api/ai-editor/chat", json=BODY, headers={"X-Chat-Turn-Id": "turn"}).json()
            == result
        )
        assert len(model.requests) == 1
        history = client.get(endpoint + "/messages").json()
        assert history["runId"] == identifier
        assert all(item["metadata_json"]["runId"] == identifier for item in history["items"])
    snapshot = store.get(identifier)
    assert snapshot["status"] == "completed"
    assert snapshot["artifacts"][0]["status"] == decision
    assert ("appliedTo" in snapshot["artifacts"][0]["metadata"]) is (decision == "accepted")
    assert_wire(snapshot)


def test_source_run_journal_no_longer_creates_a_delivery_outbox(tmp_path):
    store = RunStore(tmp_path / "run-store")
    identifier, _ = store.reserve(BODY)
    store.finish(BODY["requestId"], {"kind": "message", "message": "Done"})
    assert RunStore(store.path).get(identifier)["status"] == "completed"
    with store.transaction() as db:
        assert (
            db.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema=current_schema() AND table_name='run_outbox'"
            ).fetchone()
            is None
        )


@pytest.mark.parametrize("outcome,status", [("stopped", "cancelled"), ("error", "failed")])
def test_nonhuman_failure_invalidates_preview_without_faking_a_rejection(tmp_path, outcome, status):
    store = RunStore(tmp_path / "run-store")
    identifier, _ = store.reserve(BODY, "turn")
    store.finish(BODY["requestId"], proposal(BODY))
    value = {"outcome": outcome}
    if outcome == "error":
        value["message"] = "The editor rejected a stale local preview."
    store.decision(BODY["documentId"], "turn", value)
    store.finish_decision(identifier)
    snapshot = store.get(identifier)
    assert snapshot["status"] == status
    assert snapshot["artifacts"][0]["status"] == "obsolete"
    assert "appliedTo" not in snapshot["artifacts"][0]["metadata"]
    assert snapshot["steps"][-1]["kind"] == "human-review"
    assert snapshot["steps"][-1]["status"] == "skipped"
    assert store.decision(BODY["documentId"], "turn", value) == (identifier, True)
    store.finish_decision(identifier)
    assert store.get(identifier) == snapshot
    assert_wire(snapshot)


def test_obsolete_core_page_is_readable_and_excluded_from_next_model_context():
    async def scenario():
        message = {
            "id": "turn-assistant",
            "review_case_id": "document-1",
            "sequence": 2,
            "role": "assistant",
            "content": "Obsolete preview",
            "status": "obsolete",
            "metadata_json": {
                "turnId": "turn",
                "exchange": {
                    "instruction": "Old instruction",
                    "response": "Unused proposal",
                    "outcome": "rejected",
                },
            },
            "created_at": "2026-11-19T00:00:00+00:00",
        }

        class Store:
            def list_chat_messages(self, document, limit, before):
                return [message], False

        page = await LocalChatStore(Store()).list("document-1")
        from lunar_api.services.studio.chat_history import conversation_from_history

        assert page["items"][0]["status"] == "obsolete"
        assert conversation_from_history(page)["exchanges"] == []

    asyncio.run(scenario())
