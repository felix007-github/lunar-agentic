import asyncio
import hashlib
import json
from copy import deepcopy
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from lunar_api.studio.app import create_app
from lunar_api.studio.core.config import Settings
from lunar_api.studio.core.errors import ServiceError
from lunar_api.studio.services import evaluations as evaluator


def config(**values):
    return Settings(
        _env_file=None,
        ai_provider="gateway",
        ai_gateway_endpoint="http://gateway.test/v1",
        ai_gateway_tenant_key="secret-not-in-reports",
        ai_model="online-model",
        evaluation_models="candidate-model,online-model,candidate-model",
        evaluation_model_revision="test-v1",
        **values,
    )


def dataset():
    root = next(
        parent
        for parent in Path(__file__).parents
        if (parent / "contracts/agent-evaluation-v1/datasets/studio-summary-v1.json").is_file()
    )
    return json.loads(
        (root / "contracts/agent-evaluation-v1/datasets/studio-summary-v1.json").read_text("utf-8")
    )


def body(settings, strategy="direct", calls=None):
    identity = evaluator.catalog(settings)
    case = dataset()["cases"][0]
    return {
        "executionId": "execution-test",
        "caseId": case["id"],
        "inputHash": evaluator.digest(case["input"]),
        "expectedExecutorFingerprint": identity["fingerprint"],
        "expectedModelFingerprint": identity["models"][1]["fingerprint"],
        "input": deepcopy(case["input"]),
        "variant": {
            "modelId": identity["models"][1]["id"],
            "prompt": dataset()["defaults"]["baselinePrompt"],
            "strategyId": strategy,
        },
        "maxCalls": calls if calls is not None else (3 if strategy == "direct" else 9),
    }


def summary(overview="Delivery is due on 2027-02-18."):
    return json.dumps(
        {
            "kind": "document_summary",
            "title": "Content Summary",
            "overview": overview,
            "keyPoints": ["Acceptance has not been completed."],
            "summary": "Generate the summary",
        }
    )


def response(raw=None, usage=True):
    value = {"choices": [{"message": {"content": raw if raw is not None else summary()}}]}
    if usage:
        value["usage"] = {"prompt_tokens": 17, "completion_tokens": 11, "total_tokens": 28}
    return httpx.Response(200, json=value)


async def perform(settings, value, handler):
    model, identity = evaluator.preflight(settings, value)
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        return await evaluator.execute(settings, client, value, model, identity)


@pytest.mark.parametrize("strategy,count", [("direct", 1), ("map_reduce", 3)])
def test_real_summary_pipeline_and_http_evidence_without_online_mutation(strategy, count):
    settings, requests = config(), []
    value = body(settings, strategy)

    def handler(request):
        payload = json.loads(request.content)
        assert request.headers["authorization"] == "Bearer secret-not-in-reports"
        assert str(request.url) == "http://gateway.test/v1/chat/completions"
        assert payload["model"] == "candidate-model" and payload["stream"] is False
        requests.append(payload)
        return response()

    result = asyncio.run(perform(settings, value, handler))
    assert result["status"] == "completed" and len(requests) == count
    assert result["metrics"]["modelCalls"] == count
    assert result["metrics"]["totalTokens"] == 28 * count
    assert result["metrics"]["cost"] is None
    assert result["summary"]["title"] == "Content Summary"
    assert "proposal" not in result["summary"] and "operations" not in result["summary"]
    assert settings.ai_model == "online-model" and settings.ai_max_retries == 2
    assert "secret-not-in-reports" not in json.dumps(result)
    if strategy == "map_reduce":
        assert [item["stage"] for item in result["attempts"]] == ["map:1", "map:2", "reduce"]
        maps = [json.loads(request["messages"][1]["content"]) for request in requests[:2]]
        original = value["input"]["documentStructure"]["blocks"]
        assert maps[0]["documentStructure"]["blocks"] == original[:1]
        assert maps[1]["documentStructure"]["blocks"] == original[1:]
        reduced = json.loads(requests[-1]["messages"][1]["content"])
        assert [item["chunkIndex"] for item in reduced["documentSummaryParts"]] == [1, 2]
        assert all(
            item["overview"] == result["summary"]["overview"]
            for item in reduced["documentSummaryParts"]
        )


def test_repair_attempts_are_real_counted_and_budget_stops_before_http():
    for maximum, expected, status in [(1, 1, "failed"), (3, 2, "completed")]:
        settings, calls = config(), []

        def handler(request, calls=calls):
            calls.append(json.loads(request.content))
            return response("not-json" if len(calls) == 1 else summary())

        result = asyncio.run(perform(settings, body(settings, calls=maximum), handler))
        assert len(calls) == result["metrics"]["modelCalls"] == expected
        assert result["status"] == status
        if maximum == 1:
            assert result["error"]["code"] == "evaluation-budget-exhausted"
        else:
            assert "correctionRequired" in calls[-1]["messages"][-1]["content"]
        assert all(item["stage"] == "direct" for item in result["attempts"])


def test_worst_case_repairs_have_nine_actual_calls():
    settings, calls = config(), []

    def handler(request):
        calls.append(request)
        # Each stage repairs malformed JSON, then repairs a Chinese summary.
        outputs = ["not-json", summary("中文摘要"), summary()]
        return response(outputs[(len(calls) - 1) % 3])

    result = asyncio.run(perform(settings, body(settings, "map_reduce"), handler))
    assert result["status"] == "completed" and result["metrics"]["modelCalls"] == 9
    assert [item["stage"] for item in result["attempts"]] == ["map:1"] * 3 + ["map:2"] * 3 + [
        "reduce"
    ] * 3


@pytest.mark.parametrize("status", [401, 429, 503])
def test_gateway_http_failures_are_not_retried_or_leaked(status):
    settings, calls = config(), []

    def handler(request):
        calls.append(request)
        return httpx.Response(status, text="private-upstream-error")

    result = asyncio.run(perform(settings, body(settings), handler))
    assert result["status"] == "failed" and len(calls) == 1
    assert result["attempts"][0]["status"] == "failed"
    assert result["metrics"]["inputTokens"] is None
    assert "private-upstream-error" not in json.dumps(result)


def test_missing_usage_is_null_and_output_is_bounded_with_full_digest():
    settings = config()
    raw = summary() + " " * 25000
    result = asyncio.run(
        perform(settings, body(settings), lambda request: response(raw, usage=False))
    )
    recorded = result["attempts"][0]["output"]
    assert result["status"] == "completed"
    assert len(recorded["text"]) == 20000 and recorded["truncated"] is True
    assert recorded["originalCharacters"] == len(raw)
    assert recorded["sha256"] == hashlib.sha256(raw.encode()).hexdigest()
    assert result["metrics"]["inputTokens"] is None and result["metrics"]["cost"] is None


@pytest.mark.parametrize(
    "mutation",
    [
        lambda item: item.update(extra="not-allowed"),
        lambda item: item["variant"].update(endpoint="http://attacker.test"),
        lambda item: item["variant"].update(prompt="x" * 1601),
        lambda item: item.update(maxCalls=True),
        lambda item: item.update(maxCalls=4),
        lambda item: item.update(inputHash="0" * 64),
        lambda item: item["input"]["documentStructure"].update(truncated=False),
        lambda item: item["input"]["documentStructure"]["blocks"][0].update(text="x" * 16001),
        lambda item: item["input"]["documentStructure"]["blocks"][0].update(
            children=[{"text": "x" * 17000}]
        ),
        lambda item: item["input"]["documentStructure"]["blocks"][0].update(level=float("nan")),
    ],
)
def test_strict_preflight_rejects_untrusted_fields_and_budget(mutation):
    settings = config()
    value = body(settings)
    mutation(value)
    with pytest.raises(ServiceError) as failure:
        evaluator.preflight(settings, value)
    assert failure.value.status == 400


def test_model_and_executor_identity_and_public_catalog_are_safe(monkeypatch):
    settings = config()
    identity = evaluator.catalog(settings)
    assert len(identity["models"]) == 2
    assert "gateway.test" not in json.dumps(identity)
    assert "secret-not-in-reports" not in json.dumps(identity)
    for field in ("expectedExecutorFingerprint", "expectedModelFingerprint"):
        value = body(settings)
        value[field] = "0" * 64
        with pytest.raises(ServiceError) as failure:
            evaluator.preflight(settings, value)
        assert failure.value.status == 409
    assert (
        evaluator.catalog(settings.model_copy(update={"evaluation_model_revision": "v2"}))[
            "fingerprint"
        ]
        != identity["fingerprint"]
    )
    assert (
        evaluator.catalog(settings.model_copy(update={"ai_provider": "none"}))["models"][0][
            "configured"
        ]
        is False
    )
    value = body(settings)
    monkeypatch.setattr(evaluator, "sources", lambda: {"changed": "code"})
    with pytest.raises(ServiceError) as failure:
        evaluator.preflight(settings, value)
    assert failure.value.status == 409


def test_canonical_rejects_non_finite_json_and_budget_covers_all_flat_block_text():
    with pytest.raises(ValueError):
        evaluator.canonical({"value": float("nan")})
    settings = config()
    value = body(settings)
    blocks = value["input"]["documentStructure"]["blocks"]
    blocks[0].update(kind="table-cell", text="x" * 8000)
    blocks[1].update(kind="math", text="x" * 4000, latex="x" * 4001)
    value["inputHash"] = evaluator.digest(value["input"])
    with pytest.raises(ServiceError) as failure:
        evaluator.preflight(settings, value)
    assert failure.value.status == 400


def test_unconfigured_model_preflight_is_503_without_execution():
    settings = config().model_copy(update={"ai_provider": "none"})
    value = body(settings)
    with pytest.raises(ServiceError) as failure:
        evaluator.preflight(settings, value)
    assert failure.value.status == 503


def test_identity_change_during_execution_invalidates_completed_summary(monkeypatch):
    settings = config()
    value = body(settings)
    model, identity = evaluator.preflight(settings, value)

    def handler(request):
        monkeypatch.setattr(evaluator, "sources", lambda: {"changed": "during execution"})
        return response()

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await evaluator.execute(settings, client, value, model, identity)

    result = asyncio.run(scenario())
    assert result["status"] == "failed" and result["summary"] is None
    assert result["error"]["code"] == "evaluation-identity-changed"
    assert result["metrics"]["modelCalls"] == 1


def test_shared_gateway_source_identity_invalidates_old_evaluation(monkeypatch):
    settings = config()
    value = body(settings)
    monkeypatch.setattr(evaluator, "implementation_fingerprint", lambda: "0" * 64)
    with pytest.raises(ServiceError) as failure:
        evaluator.preflight(settings, value)
    assert failure.value.status == 409


def test_real_task_cancellation_and_deadline_leave_no_running_model(monkeypatch):
    async def scenario(cancel):
        settings, started, stopped = config(), asyncio.Event(), asyncio.Event()

        async def handler(request):
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            value = body(settings)
            model, identity = evaluator.preflight(settings, value)
            task = asyncio.create_task(evaluator.execute(settings, client, value, model, identity))
            await asyncio.wait_for(started.wait(), 2)
            if cancel:
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
            else:
                result = await task
                assert (
                    result["status"] == "failed" and result["error"]["code"] == "evaluation-timeout"
                )
                assert result["attempts"][0]["status"] == "cancelled"
            assert stopped.is_set()

    asyncio.run(scenario(True))
    monkeypatch.setattr(evaluator, "TIMEOUT_SECONDS", 0.03)
    asyncio.run(scenario(False))


@pytest.mark.parametrize(
    "peer,headers,status",
    [
        ("127.0.0.1", {}, 403),
        ("127.0.0.1", {"x-agent-service": "rsi-memory", "origin": ""}, 403),
        ("192.0.2.10", {"x-agent-service": "rsi-memory"}, 403),
        ("127.0.0.1", {"x-agent-service": "rsi-memory"}, 200),
    ],
)
def test_catalog_boundary_no_models_or_user_storage(peer, headers, status, tmp_path):
    app = create_app(Settings(_env_file=None, ai_provider="none", data_dir=tmp_path / "data"))
    with TestClient(app, client=(peer, 1234)) as client:
        result = client.get("/internal/evaluations/catalog", headers=headers)
        assert result.status_code == status
        if status == 200:
            assert result.json()["models"][0]["configured"] is False
        assert app.state.studio.runs.list() == []
        assert not (tmp_path / "data" / "runs.sqlite3").exists()


def test_internal_execute_reuses_http_client_and_never_calls_user_services(tmp_path):
    settings = config(data_dir=tmp_path / "data")
    app = create_app(settings)
    requests = []

    def handler(request):
        requests.append(request)
        return response()

    with TestClient(app, client=("127.0.0.1", 1234)) as client:
        fake = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        app.state.studio.evaluation_http = fake
        try:
            result = client.post(
                "/internal/evaluations/execute",
                json=body(settings),
                headers={"x-agent-service": "rsi-memory"},
            )
            assert result.status_code == 200 and result.json()["status"] == "completed"
            assert len(requests) == 1 and requests[0].url.host == "gateway.test"
            assert app.state.studio.provider.client.settings.ai_model == "online-model"
            assert app.state.studio.runs.list() == []
            assert not (tmp_path / "data" / "runs.sqlite3").exists()
        finally:
            client.portal.call(fake.aclose)
