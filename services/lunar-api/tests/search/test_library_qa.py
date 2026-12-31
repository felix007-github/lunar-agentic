"""Shared library retrieval and citations cross the AI boundary as authorized snapshots."""

import asyncio
import copy
import hashlib
import json

import httpx
import pytest
from lunar_ai import client as ai_transport
from lunar_ai.app import create_app as create_ai_app
from lunar_ai.client import AIClient
from lunar_ai.common.search.citations import TABLE_ROW_BLOCK_PREFIX, rag_quote_id
from lunar_ai.config import Settings as AISettings
from lunar_ai.errors import AIServiceError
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
@pytest.mark.parametrize("forged", [False, True])
async def test_table_row_citations_verify_the_grouped_text_and_locate_the_original_cell(forged):
    section = "验收与付款"
    row_text = "阶段：项目验收；占比：30%；金额：二十四万元；证明材料：双方验收确认单"
    cells = ["项目验收", "30%", "二十四万元", "双方验收确认单"]
    ids = [f"b{number:06}" for number in range(2, 6)]
    document = {
        **DOCUMENT,
        "blocks": [
            {"id": "previous", "text": "项目验收", "section": "摘要"},
            *[
                {"id": cell_id, "text": text, "section": section}
                for cell_id, text in zip(ids, cells, strict=True)
            ],
        ],
    }
    document["blocks"][1]["tableEvidence"] = {"text": row_text, "cellBlockIds": ids}
    row_id = TABLE_ROW_BLOCK_PREFIX + ids[0]

    async def remote(operation, payload):
        if operation == "search.library_retrieve":
            blocks = payload["documents"][0]["blocks"]
            assert blocks[-1] == {"id": row_id, "text": row_text, "section": section}
            assert all(block["id"] not in ids for block in blocks)
            engine = DataBankRetrieval()
            try:
                return await engine.retrieve(
                    payload["scope"], payload["documents"], payload["query"]
                )
            finally:
                await engine.aclose()
        hit = next(hit for hit in payload["retrieval"]["hits"] if hit["blockIds"] == [row_id])
        quote = row_text.replace("30%", "40%") if forged else row_text
        source_id = rag_quote_id(hit["chunkId"], quote, first=True)
        return {
            "summary": {
                "conclusion": "项目验收对应合同价款的 30%。",
                "limitations": "",
                "points": [{"text": quote, "citationIds": [source_id]}],
            },
            "sources": [
                {
                    "id": source_id,
                    "itemId": document["itemId"],
                    "revision": document["revision"],
                    "text": quote,
                    "blockIds": [row_id],
                }
            ],
        }

    async def run():
        return await answer_library_question(
            lambda _question: {"scope": "table-test", "documents": [document]},
            lambda _documents: None,
            "项目验收对应什么金额和证明材料？",
            model,
            remote=remote,
        )

    if forged:
        with pytest.raises(ServiceError) as error:
            await run()
        assert error.value.status == 502
        return
    (source,) = (await run())["sources"]
    assert source["text"] == row_text and source["blockIds"] == ids
    assert source["blockId"] == ids[0]
    assert source["location"]["quote"] == "项目验收"
    assert source["location"]["occurrence"] == 1 and source["location"]["matchCount"] == 2


@pytest.mark.anyio
@pytest.mark.parametrize("english", [False, True])
async def test_remote_library_qa_keeps_compute_in_ai_and_validates_the_same_snapshot(english):
    calls = []
    authorized = snapshot(QUESTION)
    if english:
        authorized.update(
            library_scope="stable-library",
            query_terms=["evidence"],
            lexical_evidence_terms=["evidence"],
        )

    async def no_local_model(_messages):
        pytest.fail("Production remote work must not call the API's model callback")

    async def remote(operation, payload):
        calls.append(operation)
        if operation == "search.library_retrieve":
            expected = {"scope", "documents", "query", "limit"}
            if english:
                expected.update({"libraryScope", "lexicalEvidenceTerms"})
                assert payload["libraryScope"] == "stable-library"
                assert payload["lexicalEvidenceTerms"] == ["evidence"]
                assert payload["query"] == f"{QUESTION}\nevidence"
            assert set(payload) == expected
            assert payload["documents"] == [DOCUMENT]
            return await DataBankRetrieval().retrieve(
                payload["scope"],
                payload["documents"],
                payload["query"],
                limit=payload["limit"],
            )
        assert operation == "search.library_answer"
        assert payload["question"] == QUESTION
        return {
            **await engine_answer(payload["question"], payload["retrieval"], model),
            "_modelCalls": 1,
        }

    result = await answer_library_question(
        lambda _question, **_options: authorized,
        lambda _documents: None,
        QUESTION,
        no_local_model,
        remote=remote,
        search_terms=("无关规划词",) if english else (),
    )
    assert calls == ["search.library_retrieve", "search.library_answer"]
    assert result["_modelCalls"] == 1
    assert result["sources"][0]["revision"] == DOCUMENT["revision"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    "first_answer",
    ["valid", "abstention", "invalid-quote", "invalid-value", "invalid-model", "index-pending", "partial-index"],
)
async def test_pageindex_uses_the_same_snapshot_for_a_verified_answer_or_mixed_fallback(
    first_answer,
):
    authorized = snapshot(QUESTION)
    authorized["documents"][0]["blocks"].append(
        {"id": "summary", "text": "编写者摘要不应作为原文。", "supplemental": True}
    )
    question = QUESTION + " 请引用原文。"
    packets, verified, snapshot_calls = [], [], []

    def read_snapshot(original):
        snapshot_calls.append(original)
        return authorized

    async def internal(request):
        packet = json.loads(request.content)
        packets.append(packet)
        operation, payload = packet["operation"], packet["payload"]
        if operation == "search.library_retrieve":
            fallback = payload.get("strategy") == "hybrid"
            assert payload["documents"] == [DOCUMENT]
            retrieval = await DataBankRetrieval().retrieve(
                payload["scope"], payload["documents"], payload["query"]
            )
            retrieval.update(
                mode="hybrid" if fallback else "pageindex", _modelCalls=int(not fallback)
            )
            if fallback and first_answer == "index-pending":
                retrieval.update(mode="lexical", fallbackReason="vector-index-pending")
            if fallback and first_answer == "partial-index":
                retrieval.update(
                    vectorCoverage="partial", vectorFallbackReason="vector-index-pending"
                )
            return httpx.Response(200, json={"result": retrieval})
        assert operation == "search.library_answer"
        retrieval = payload["retrieval"]
        answer = await engine_answer(payload["question"], retrieval, model)
        answer["_modelCalls"] = 1
        if retrieval["mode"] == "pageindex":
            if first_answer in ("abstention", "index-pending", "partial-index"):
                answer["sources"] = []
            elif first_answer == "invalid-quote":
                answer["sources"][0]["text"] = "不是资料中的原文。"
            elif first_answer == "invalid-value":
                answer["summary"]["conclusion"] = "技术负责人须在 30 天内核对 800 万元。"
            elif first_answer == "invalid-model":
                error = AIServiceError(502, "invalid-library-answer", "原文引用校验失败。")
                return httpx.Response(error.status, json={"error": error.as_dict()})
        return httpx.Response(200, json={"result": answer})

    async with httpx.AsyncClient(transport=httpx.MockTransport(internal)) as http:
        provider = Provider({}, ai_client=AIClient("http://ai.test", "test-token", client=http))
        result = await answer_library_question(
            read_snapshot,
            lambda documents: verified.append(copy.deepcopy(documents)),
            question,
            model,
            remote=provider.capability,
        )

    assert snapshot_calls == [question]
    assert result["sources"][0]["location"]["quote"] == QUOTE
    expected_operations = ["search.library_retrieve", "search.library_answer"]
    fallback = first_answer != "valid"
    if fallback:
        expected_operations *= 2
        assert packets[2]["payload"] == {**packets[0]["payload"], "strategy": "hybrid"}
        assert result["retrieval"]["fallbackReason"] == "pageindex_no_verified_answer"
        if first_answer in ("index-pending", "partial-index"):
            assert result["retrieval"]["vectorFallbackReason"] == "vector-index-pending"
        if first_answer == "partial-index":
            assert result["retrieval"]["vectorCoverage"] == "partial"
    assert [packet["operation"] for packet in packets] == expected_operations
    assert verified == [authorized["documents"]] * (5 if fallback else 3)
    assert result["_modelCalls"] == (3 if fallback else 2)
    expected_mode = (
        "lexical" if first_answer == "index-pending" else "hybrid" if fallback else "pageindex"
    )
    assert result["retrieval"]["mode"] == expected_mode


@pytest.mark.anyio
async def test_pageindex_fallback_does_not_send_a_snapshot_after_access_changes():
    checks = 0
    calls = []

    def validate(documents):
        nonlocal checks
        assert documents == [DOCUMENT]
        checks += 1
        if checks == 3:
            raise ServiceError(409, "资料原文或权限发生变化。")

    async def remote(operation, payload):
        calls.append(operation)
        if operation == "search.library_retrieve":
            assert "strategy" not in payload
            retrieval = await DataBankRetrieval().retrieve(
                payload["scope"], payload["documents"], payload["query"]
            )
            return {**retrieval, "mode": "pageindex"}
        return {
            "summary": {"conclusion": "没有依据", "limitations": "", "points": []},
            "sources": [],
        }

    with pytest.raises(ServiceError) as failed:
        await answer_library_question(snapshot, validate, QUESTION, model, remote=remote)
    assert failed.value.status == 409
    assert calls == ["search.library_retrieve", "search.library_answer"]


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("question", "targeted"),
    [
        ("交活后怎么打钱", True),
        ("供应方交活之后，钱分几次打？最后那笔要满足什么门槛？", True),
        ("交活后怎么打钱？系统中断后怎么复盘？", False),
        ("这两份合同交活后分别怎么打钱？", False),
    ],
)
async def test_payment_section_recovery_rpc_only_targets_the_focused_question(
    tmp_path, question, targeted
):
    quote = "甲方应于收到合格发票之日起五个工作日内汇至指定账户。"
    section = "第四条 付款方式"
    contract = {
        **DOCUMENT,
        "title": "技术服务协议",
        "documentType": "contract",
        "blocks": [
            {
                "id": f"acceptance-{index}",
                "text": f"交付后由专员验收交付成果并签署验收单。批次 {index}。",
                "section": "第三条 交付验收",
            }
            for index in range(16)
        ]
        + [
            {"id": "payment-heading", "text": section, "section": section},
            {"id": "payment-clause", "text": quote, "section": section},
        ],
    }
    terms = ("付款", "支付", "交付", "验收")
    query = "\n".join((question, *terms))
    baseline = await DataBankRetrieval().retrieve("authorized-library", [contract], query)
    packets, verified = [], []

    def authorized(original, *, search_terms):
        assert original == question
        assert search_terms == terms
        return {
            "scope": "authorized-library",
            "documents": [contract],
            "prefiltered": True,
            "recovery_terms": terms,
        }

    class AnswerModel:
        async def complete(self, messages):
            request = json.loads(messages[-1]["content"])
            assert request["question"] == question
            assert len(request["evidence"]) == 12
            payment = [hit for hit in request["evidence"] if hit["blockIds"] == ["payment-clause"]]
            if not targeted:
                assert request["evidence"] == baseline["hits"]
                return json.dumps({"answer": "资料不足。", "citations": []})
            (hit,) = payment
            return json.dumps(
                {
                    "answer": "收到合格发票后五个工作日内汇款。",
                    "citations": [{"chunkId": hit["chunkId"], "quote": quote}],
                },
                ensure_ascii=False,
            )

    async def observe(request):
        packets.append(json.loads(request.content))

    async def no_local_model(_messages):
        pytest.fail("The authenticated AI RPC should answer the question")

    token = "payment-section-retrieval-test-token"
    settings = AISettings(
        env_file=tmp_path / "missing.env",
        environ={"LUNAR_AI_TOKEN": token, "STUDIO_RETRIEVAL_PROVIDER": "none"},
    )
    app = create_ai_app(settings, overrides={"models": {"search": AnswerModel()}})
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), event_hooks={"request": [observe]}
        ) as client:
            provider = await Provider(
                {}, ai_client=AIClient("http://ai.test", token, client=client)
            ).bind_ai()
            result = await answer_library_question(
                authorized,
                lambda documents: verified.append(copy.deepcopy(documents)),
                question,
                no_local_model,
                remote=provider.capability,
                search_terms=terms,
            )

    assert [packet["operation"] for packet in packets] == [
        "system.identity",
        "search.library_retrieve",
        "search.library_answer",
    ]
    retrieval = packets[1]["payload"]
    assert retrieval["limit"] == 12
    assert retrieval["documents"] == [contract]
    assert retrieval["query"] == query
    assert verified == [[contract]] * 3
    if targeted:
        assert retrieval["paymentSectionRecovery"] is True
        (source,) = result["sources"]
        assert source["revision"] == contract["revision"]
        assert source["blockIds"] == ["payment-clause"]
        assert source["location"]["quote"] == quote
    else:
        assert "paymentSectionRecovery" not in retrieval
        assert result["sources"] == [] and result["evaluation"]["abstained"]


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
@pytest.mark.parametrize("mode", ["hybrid", "pageindex"])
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
async def test_invalid_or_cross_scope_hits_never_reach_the_answer_model(field, value, mode):
    async def remote(operation, payload):
        assert operation == "search.library_retrieve", "Invalid hits must stop before generation"
        retrieval = await DataBankRetrieval().retrieve(
            payload["scope"],
            payload["documents"],
            payload["query"],
        )
        retrieval["hits"][0][field] = value
        retrieval["mode"] = mode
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
@pytest.mark.parametrize("tampering", [None, "wrong-digest", "repeat-quote", "repeat-id"])
async def test_recovery_objective_quotes_share_a_chunk_but_have_distinct_verified_ids(tampering):
    quote_rto = "The recovery time objective is two hours."
    quote_rpo = "The recovery point objective is twenty-four hours."
    document = {**DOCUMENT, "blocks": [{"id": "b000001", "text": f"{quote_rto} {quote_rpo}"}]}
    question = "What are the recovery time objective and recovery point objective?"

    async def remote(operation, payload):
        if operation == "search.library_retrieve":
            return await DataBankRetrieval().retrieve(
                payload["scope"], payload["documents"], payload["query"], limit=payload["limit"]
            )
        (hit,) = payload["retrieval"]["hits"]
        first = f"rag:{hit['chunkId']}"
        quote_two = quote_rto if tampering == "repeat-quote" else quote_rpo
        digest = hashlib.sha256(quote_two.encode("utf-8")).hexdigest()[:12]
        second = f"{first}:{digest}"
        if tampering == "wrong-digest":
            second = f"{first}:000000000000"
        if tampering == "repeat-id":
            second = first
        citations = [(first, quote_rto), (second, quote_two)]
        return {
            "summary": {
                "conclusion": "The recovery time and recovery point have different targets.",
                "points": [
                    {"text": quote, "citationIds": [identifier]} for identifier, quote in citations
                ],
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
                for identifier, quote in citations
            ],
        }

    async def answer():
        return await answer_library_question(
            lambda _question: {"scope": "scope", "documents": [document]},
            lambda _documents: None,
            question,
            model,
            remote=remote,
        )

    if tampering:
        with pytest.raises(ServiceError) as failed:
            await answer()
        assert failed.value.status == 502
    else:
        result = await answer()
        first, second = result["sources"]
        assert second["id"].startswith(first["id"] + ":")
        assert [source["location"]["quote"] for source in result["sources"]] == [
            quote_rto,
            quote_rpo,
        ]
        assert [point["citationIds"] for point in result["summary"]["points"]] == [
            [first["id"]],
            [second["id"]],
        ]


@pytest.mark.anyio
async def test_revoked_snapshot_is_rejected_before_any_ai_rpc():
    def revoked(_documents):
        raise ServiceError(409, "资料已撤回")

    async def forbidden(*_args, **_kwargs):
        pytest.fail("A revoked snapshot must not reach retrieval or generation")

    with pytest.raises(ServiceError) as failed:
        await answer_library_question(snapshot, revoked, QUESTION, forbidden, remote=forbidden)
    assert failed.value.status == 409
