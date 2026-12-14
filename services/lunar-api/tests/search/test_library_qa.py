"""Shared library retrieval and citations cross the AI boundary as authorized snapshots."""

import asyncio
import copy
import json

import httpx
import pytest
from lunar_ai import client as ai_transport
from lunar_ai.client import AIClient
from lunar_ai.protocol import MAX_REQUEST_BYTES
from lunar_ai.services.search.library_answers import answer_library_question as engine_answer
from lunar_ai.services.search.library_retrieval import MAX_BLOCK_TEXT, MAX_TEXT, DataBankRetrieval

from lunar_api.common.errors import ServiceError
from lunar_api.integrations.search.provider import Provider
from lunar_api.services.search.library_qa import answer_library_question

QUOTE = "生产系统变更必须经技术负责人复核并记录回滚方案。"
DOCUMENT = {
    "itemId": "b123456789ab",
    "title": "生产变更管理制度",
    "revision": "current-version",
    "documentType": "business",
    "blocks": [
        {"id": "b000001", "text": "变更审批", "section": "变更审批"},
        {"id": "b000002", "text": QUOTE, "section": "变更审批"},
        {"id": "b000003", "text": QUOTE, "section": "变更审批"},
    ],
}
QUESTION = "生产系统变更需要什么审批和回滚准备？"


@pytest.fixture
def anyio_backend():
    return "asyncio", {"loop_factory": asyncio.SelectorEventLoop}


def snapshot(_question):
    return {"scope": "authorized-library", "documents": [copy.deepcopy(DOCUMENT)]}


async def model(messages):
    request = json.loads(messages[-1]["content"])
    hit = next(hit for hit in request["evidence"] if hit["blockIds"] == ["b000003"])
    return json.dumps(
        {
            "answer": "需要技术负责人复核，同时记录回滚方案。",
            "citations": [{"chunkId": hit["chunkId"], "quote": QUOTE}],
        },
        ensure_ascii=False,
    )


@pytest.mark.anyio
async def test_local_explicit_provider_answers_from_current_sources_and_rebuilds_locations():
    checked = []
    result = await answer_library_question(
        snapshot,
        lambda documents: checked.append(copy.deepcopy(documents)),
        QUESTION,
        model,
    )
    assert result["retrieval"]["mode"] == "lexical"
    assert len(checked) == 3 and all(batch == [DOCUMENT] for batch in checked)
    source = result["sources"][0]
    assert source["itemId"] == DOCUMENT["itemId"]
    assert source["text"] == QUOTE and source["blockIds"] == ["b000003"]
    assert source["location"]["occurrence"] == 1
    assert source["location"]["matchCount"] == 2
    assert source["location"]["quote"] == QUOTE


@pytest.mark.anyio
async def test_remote_library_qa_keeps_compute_in_ai_and_validates_the_same_snapshot():
    calls = []

    async def no_local_model(_messages):
        pytest.fail("Production remote work must not call the API's model callback")

    async def remote(operation, payload):
        calls.append(operation)
        if operation == "search.library_retrieve":
            assert set(payload) == {"scope", "documents", "query", "limit"}
            assert payload["documents"] == [DOCUMENT]
            return await DataBankRetrieval().retrieve(
                payload["scope"],
                payload["documents"],
                payload["query"],
                limit=payload["limit"],
            )
        assert operation == "search.library_answer"
        return {
            **await engine_answer(payload["question"], payload["retrieval"], model),
            "_modelCalls": 1,
        }

    result = await answer_library_question(
        snapshot,
        lambda _documents: None,
        QUESTION,
        no_local_model,
        remote=remote,
    )
    assert calls == ["search.library_retrieve", "search.library_answer"]
    assert result["_modelCalls"] == 1
    assert result["sources"][0]["revision"] == DOCUMENT["revision"]


@pytest.mark.anyio
@pytest.mark.parametrize("overflow", [0, 1])
async def test_library_retrieval_budgets_the_exact_http_body(monkeypatch, overflow):
    authorized = snapshot(QUESTION)
    authorized["documents"][0]["blocks"][0]["text"] = '合成资料 🌙\n带引号 " 和反斜杠 \\。'
    url = "http://ai.test/internal/execute"
    envelope = {
        "operation": "search.library_retrieve",
        "payload": {**authorized, "query": QUESTION, "limit": 12},
    }
    body = httpx.Request("POST", url, json=envelope).content
    monkeypatch.setattr(ai_transport, "MAX_REQUEST_BYTES", len(body) - overflow)
    operations = []

    def handle(request):
        operation = json.loads(request.content)["operation"]
        operations.append(operation)
        if operation == "search.library_retrieve":
            assert request.content == body
            assert request.headers["content-type"] == "application/json"
            return httpx.Response(200, json={"result": {"mode": "lexical", "hits": []}})
        assert operation == "search.library_answer"
        return httpx.Response(
            200,
            json={
                "result": {
                    "summary": {"conclusion": "资料不足", "limitations": "", "points": []},
                    "sources": [],
                }
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        provider = Provider({}, ai_client=AIClient("http://ai.test", "test-token", client=client))

        async def answer():
            return await answer_library_question(
                lambda _question: authorized,
                lambda _documents: None,
                QUESTION,
                model,
                remote=provider.capability,
            )

        if overflow:
            with pytest.raises(ServiceError, match="缩小资料范围") as failure:
                await answer()
            assert failure.value.status == 413
            assert operations == []
        else:
            result = await answer()
            assert result["evaluation"]["abstained"] is True
            assert operations == ["search.library_retrieve", "search.library_answer"]


@pytest.mark.anyio
@pytest.mark.parametrize("overflow", ["documents", "text", "block"])
async def test_library_qa_rejects_snapshot_overflow_before_remote_request(overflow):
    if overflow == "documents":
        documents = [
            {
                "itemId": str(index),
                "title": "Policy",
                "revision": "1",
                "blocks": [{"id": "b", "text": "Sample"}],
            }
            for index in range(4_001)
        ]
    elif overflow == "text":
        full_blocks, remainder = divmod(MAX_TEXT + 1, MAX_BLOCK_TEXT)
        documents = [
            {
                **DOCUMENT,
                "blocks": [
                    {"id": str(index), "text": "x" * length}
                    for index, length in enumerate([MAX_BLOCK_TEXT] * full_blocks + [remainder])
                ],
            }
        ]
    else:
        documents = [
            {**DOCUMENT, "blocks": [{"id": "oversized", "text": "x" * (MAX_BLOCK_TEXT + 1)}]}
        ]
    authorized = {"scope": "shared", "documents": documents}
    body = httpx.Request(
        "POST",
        "http://ai.test/internal/execute",
        json={
            "operation": "search.library_retrieve",
            "payload": {**authorized, "query": QUESTION, "limit": 12},
        },
    ).content
    assert len(body) < (512 * 1024 if overflow == "documents" else MAX_REQUEST_BYTES)

    async def remote(_operation, _payload):
        pytest.fail("Over-capacity documents must not cross the AI boundary")

    with pytest.raises(ServiceError, match="请指定资料 ID 或完整名称") as failure:
        await answer_library_question(
            lambda _question: authorized, lambda _documents: None, QUESTION, model, remote=remote
        )
    assert failure.value.status == 413


@pytest.mark.anyio
@pytest.mark.parametrize(
    "field,value",
    [
        ("itemId", "an-unauthorized-private-document"),
        ("revision", "stale-version"),
        ("text", "编造的原文段落，不能用于回答。"),
        ("startOffset", -1),
        ("blockIds", ["private-block"]),
        ("score", float("nan")),
    ],
)
async def test_invalid_or_cross_scope_hits_never_reach_the_answer_model(field, value):
    async def remote(operation, payload):
        assert operation == "search.library_retrieve", "Invalid hits must stop before generation"
        retrieval = await DataBankRetrieval().retrieve(
            payload["scope"],
            payload["documents"],
            payload["query"],
        )
        retrieval["hits"][0][field] = value
        return retrieval

    with pytest.raises(ServiceError) as failed:
        await answer_library_question(
            snapshot, lambda _documents: None, QUESTION, model, remote=remote
        )
    assert failed.value.status == 502


@pytest.mark.anyio
async def test_concurrent_document_change_refuses_to_publish_an_outdated_answer():
    validations = 0

    def validate(documents):
        nonlocal validations
        validations += 1
        assert documents == [DOCUMENT]
        if validations == 3:
            raise ServiceError(409, "资料已更新")

    with pytest.raises(ServiceError) as failed:
        await answer_library_question(snapshot, validate, QUESTION, model)
    assert failed.value.status == 409


@pytest.mark.anyio
async def test_unsupported_pdf_is_disclosed_and_no_evidence_skips_generation():
    async def forbidden(_messages):
        pytest.fail("No readable evidence must not call the answer model")

    result = await answer_library_question(
        lambda _question: {
            "scope": "authorized-library",
            "documents": [],
            "unreadable": [
                {"itemId": "b123456789ab", "title": "扫描件", "fileType": "application/pdf"}
            ],
        },
        lambda _documents: None,
        QUESTION,
        forbidden,
    )
    assert result["sources"] == []
    assert "1 份资料暂无可读取正文" in result["summary"]["limitations"]
    assert result["evaluation"]["abstained"] is True


@pytest.mark.anyio
@pytest.mark.parametrize("claimed_abstention", [True, False])
async def test_unreferenced_remote_claim_is_replaced_with_a_server_owned_refusal(
    claimed_abstention,
):
    async def remote(operation, payload):
        if operation == "search.library_retrieve":
            return await DataBankRetrieval().retrieve(
                payload["scope"],
                payload["documents"],
                payload["query"],
            )
        assert operation == "search.library_answer"
        return {
            "summary": {
                "conclusion": "没有依据的结论：所有变更均可免审批。",
                "points": [],
                "limitations": "",
            },
            "sources": [],
            "evaluation": {"abstained": claimed_abstention, "passed": True},
        }

    result = await answer_library_question(
        snapshot,
        lambda _documents: None,
        QUESTION,
        model,
        remote=remote,
    )
    assert result["sources"] == []
    assert result["evaluation"]["abstained"] is True
    assert "足够的原文依据" in result["summary"]["conclusion"]
    assert "免审批" not in str(result)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "text,quote,question",
    [
        (QUOTE, QUOTE[:2], QUESTION),
        ("prefix A\u030a following material", "prefix A", "prefix"),
    ],
)
async def test_short_or_unlocatable_quotes_fail_closed(text, quote, question):
    document = {
        **DOCUMENT,
        "blocks": [{"id": "b000001", "text": text, "section": ""}],
    }

    async def remote(operation, payload):
        if operation == "search.library_retrieve":
            return await DataBankRetrieval().retrieve(
                payload["scope"],
                payload["documents"],
                payload["query"],
            )
        hit = payload["retrieval"]["hits"][0]
        identifier = "rag:" + hit["chunkId"]
        return {
            "summary": {
                "conclusion": "此结论不应在引用过短或无法定位时发布。",
                "points": [{"text": quote, "citationIds": [identifier]}],
                "limitations": "",
            },
            "sources": [
                {
                    "id": identifier,
                    "itemId": document["itemId"],
                    "revision": document["revision"],
                    "blockIds": ["b000001"],
                    "text": quote,
                }
            ],
        }

    with pytest.raises(ServiceError) as failed:
        await answer_library_question(
            lambda _question: {"scope": "scope", "documents": [document]},
            lambda _documents: None,
            question,
            model,
            remote=remote,
        )
    assert failed.value.status == 502


@pytest.mark.anyio
async def test_revoked_snapshot_is_rejected_before_any_ai_rpc():
    def revoked(_documents):
        raise ServiceError(409, "资料已撤回")

    async def forbidden(*_args, **_kwargs):
        pytest.fail("A revoked snapshot must not reach retrieval or generation")

    with pytest.raises(ServiceError) as failed:
        await answer_library_question(snapshot, revoked, QUESTION, forbidden, remote=forbidden)
    assert failed.value.status == 409
