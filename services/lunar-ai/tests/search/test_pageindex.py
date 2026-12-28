import asyncio
import json

import pytest

from lunar_ai.errors import AIServiceError
from lunar_ai.services.search.library_retrieval import validate_request
from lunar_ai.services.search.pageindex import PageIndexRetrieval


def _document(*passages, revision="revision-one", item_id="document"):
    return {
        "itemId": item_id,
        "title": "Structured document",
        "revision": revision,
        "blocks": [
            {"id": f"block-{i}", "section": heading, "text": text}
            for i, (heading, text) in enumerate(passages, 1)
        ],
    }


def _request(query, *documents, terms=(), scope="candidate-set"):
    return validate_request(
        {
            "scope": scope,
            "libraryScope": "bank",
            "query": query,
            "documents": list(documents),
            "lexicalEvidenceTerms": list(terms),
        }
    )


def _ids(nodes):
    for node in nodes:
        if "id" in node:
            yield node["id"]
        yield from _ids(node.get("children", ()))


def test_english_literal_outline_stays_scoped_and_versions_start_cold():
    original = "Confidential preamble. " * 100 + "The evidence establishes the payment date."
    additional = "Other evidence establishes the acceptance date."
    passages = (("Payment", original), ("Acceptance", additional))
    request = _request(
        "Find the exact passages with evidence.", _document(*passages), terms=("evidence",)
    )
    calls = []

    async def choose(messages):
        content = messages[-1]["content"]
        assert "Confidential preamble" not in content and additional not in content
        data = json.loads(content)
        assert data["literalTerms"] == ["evidence"]
        calls.append(data)
        return json.dumps({"ids": list(_ids(data["outline"]))})

    async def scenario():
        engine = PageIndexRetrieval()
        try:
            assert await engine.retrieve(request, choose) is None
            assert not calls
            await engine.wait_for_indexing()
            result = await engine.retrieve(request, choose)
            assert result["mode"] == "pageindex"
            assert len(calls) == 1
            assert len(result["hits"]) == 2
            for hit in result["hits"]:
                [block_id] = hit["blockIds"]
                block = next(block for block in request.documents[0].blocks if block.id == block_id)
                assert hit["itemId"] == "document" and hit["revision"] == "revision-one"
                assert hit["text"] == block.text[hit["startOffset"] : hit["endOffset"]]
            # A differently shortlisted request can reuse the same authorized version.
            other = request.model_copy(update={"scope": "another-candidate-set"})
            assert await engine.retrieve(other, choose) is not None
            updated = _request(
                request.query, _document(*passages, revision="changed"), terms=("evidence",)
            )
            assert await engine.retrieve(updated, choose) is None
            assert len(calls) == 2
        finally:
            await engine.aclose()

    asyncio.run(scenario())


def test_chinese_cross_section_question_routes_only_for_structured_candidates():
    structured = _document(
        ("验收", "交付后由委托方组织验收并出具验收证明。"),
        ("付款", "验收合格后，委托方按约定比例付款。"),
        ("保密", "合同交付涉及的秘密信息须根据约定保密。"),
    )
    query = "交付后由谁验收，付款有哪些前提？"
    request = _request(query, structured)

    async def choose(messages):
        data = json.loads(messages[-1]["content"])
        children = data["outline"][0]["children"]
        return json.dumps({"ids": [node["id"] for node in children if node["title"] != "保密"]})

    async def scenario():
        engine = PageIndexRetrieval()
        try:
            flat = _document(("", "同样涉及验收付款，但没有章节。"), item_id="flat")
            assert await engine.retrieve(_request(query, structured, flat), choose) is None
            assert await engine.retrieve(request, choose) is None
            await engine.wait_for_indexing()
            assert await engine.retrieve(_request("概括这份文件", structured), choose) is None
            result = await engine.retrieve(request, choose)
            assert {hit["section"] for hit in result["hits"]} == {"验收", "付款"}
        finally:
            await engine.aclose()

    asyncio.run(scenario())


def test_pageindex_keeps_payment_table_headers_and_short_values_together():
    milestone = "付款阶段：项目验收；占比：30%；金额：二十四万元；证明材料：双方验收确认单"
    document = _document(
        ("付款节点", "付款阶段：项目启动；占比：30%；金额：二十四万元；证明材料：启动计划"),
        ("付款节点", milestone),
        ("付款节点", "乙方提交对应证明材料及结算文件后，甲方在十个工作日内完成核对和支付。"),
        ("保密", "不得向无关人员披露双方合同交付资料。"),
    )
    for position, block in enumerate(document["blocks"][:2], 1):
        block["id"] = f"row:b{position:06}"
    request = _request("按付款条款，项目验收的付款比例、金额和对应证明材料是什么？", document)

    async def choose(messages):
        data = json.loads(messages[-1]["content"])
        return json.dumps({"ids": list(_ids(data["outline"]))})

    async def scenario():
        engine = PageIndexRetrieval()
        try:
            assert await engine.retrieve(request, choose) is None
            await engine.wait_for_indexing()
            result = await engine.retrieve(request, choose)
            assert result["mode"] == "pageindex"
            (hit,) = [hit for hit in result["hits"] if hit["blockIds"] == ["row:b000002"]]
            assert hit["text"] == milestone and hit["tableRow"] is True
        finally:
            await engine.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("failure", ["unknown", "partial", "none", "model-error"])
def test_pageindex_declines_unusable_or_incomplete_section_selection(failure):
    document = _document(
        ("Payment", "The evidence shows payment dates."),
        ("Acceptance", "The evidence also shows acceptance dates."),
    )
    request = _request("Quote occurrences of evidence.", document, terms=("evidence",))

    async def choose(messages):
        ids = list(_ids(json.loads(messages[-1]["content"])["outline"]))
        if failure == "unknown":
            return json.dumps({"ids": [ids[0], "unrelated-item:0002"]})
        if failure == "partial":
            return json.dumps({"ids": [ids[0]]})
        if failure == "none":
            return json.dumps({"ids": []})
        raise AIServiceError(502, "unavailable", "The model is temporarily unavailable.")

    async def scenario():
        engine = PageIndexRetrieval()
        try:
            assert await engine.retrieve(request, choose) is None
            await engine.wait_for_indexing()
            assert await engine.retrieve(request, choose) is None
        finally:
            await engine.aclose()

    asyncio.run(scenario())
