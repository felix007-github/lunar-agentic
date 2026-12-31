"""Grounded answers over the current authorized Data Bank body."""

import asyncio
import json

import pytest

from lunar_api.common.errors import ServiceError
from lunar_api.services.search.chat import ChatAgent
from lunar_api.services.search.material_document import answer_material_document

ITEM_ID = "7a1096afdb0d"
QUESTION = "具体是啥纠纷啊"
QUOTE = "双方争议为验收条件是否成就，及剩余服务费是否到期。"


@pytest.fixture
def anyio_backend():
    return "asyncio", {"loop_factory": asyncio.SelectorEventLoop}


def detail(content, *, file_type="text/html", identifier=ITEM_ID):
    return {
        "item": {
            "id": identifier,
            "title": "软件实施交付纠纷案例文书",
            "filename": "case.html",
            "fileType": file_type,
            "documentType": "case",
            "htmlVersion": "current-version",
        },
        "content": content,
    }


@pytest.mark.anyio
async def test_bank_answer_uses_fresh_original_with_occurrence_and_heading():
    def authorized_read(identifier):
        assert identifier == ITEM_ID
        return detail(
            f"<h2>案件背景</h2><p>{QUOTE}</p><h2>争议焦点</h2>"
            f"<p>{QUOTE}</p><p>另涉延期责任。</p>"
            "<p hidden>不可读取的材料</p>"
        )

    async def complete(messages):
        payload = json.loads(messages[-1]["content"])
        assert payload["question"] == QUESTION
        assert f"[b000004] {QUOTE}" in payload["document"]
        assert "不可读取的材料" not in payload["document"]
        return json.dumps({"content": "主要是验收条件和付款期限纠纷。", "blockIds": ["b000004"]})

    result = await answer_material_document(authorized_read, ITEM_ID, QUESTION, [], {}, complete)
    assert result["summary"]["conclusion"] == "主要是验收条件和付款期限纠纷。"
    assert result["materialContext"] == {
        "kind": "library", "id": ITEM_ID, "title": "软件实施交付纠纷案例文书",
    }
    assert result["documentContext"] == {"revision": "current-version", "blockIds": ["b000004"]}
    assert result["sources"] == [{
        "id": "b000004", "itemId": ITEM_ID, "title": "软件实施交付纠纷案例文书",
        "htmlVersion": "current-version",
        "text": QUOTE, "section": "争议焦点", "documentType": "case",
        "location": {"occurrence": 1, "matchCount": 2, "before": "争议焦点", "after": "另涉延期责任。"},
    }]


@pytest.mark.anyio
async def test_bank_answer_preserves_remote_boundary_and_requires_primary_evidence():
    async def complete(_messages):
        pytest.fail("A remote capability must own document model calls.")

    async def remote(operation, payload):
        assert operation == "search.document_answer"
        assert payload["attachment"]["kind"] == "library"
        assert payload["document"]["blocks"][0]["text"] == QUOTE
        return {"content": "无原文支持的金额。", "metadata": {"blockIds": [], "_modelCalls": 2}}

    result = await answer_material_document(
        lambda _id: detail(QUOTE, file_type="text/plain"),
        ITEM_ID, QUESTION, [], {}, complete, remote=remote,
    )
    assert result["_modelCalls"] == 2
    assert result["sources"] == []
    assert "没有找到足够的原文依据" in result["summary"]["conclusion"]


@pytest.mark.anyio
async def test_bank_answer_handles_unreadable_file_and_honors_current_read_permission():
    async def complete(_messages):
        pytest.fail("Unreadable or inaccessible files must not reach the model.")

    result = await answer_material_document(
        lambda _id: detail(None, file_type="application/pdf"), ITEM_ID, QUESTION, [], {}, complete,
    )
    assert "没有可读取的正文" in result["summary"]["conclusion"]
    assert result["sources"] == []

    def denied(_id):
        raise ServiceError(404, "资料不存在或已删除。")

    with pytest.raises(ServiceError) as error:
        await answer_material_document(denied, ITEM_ID, QUESTION, [], {}, complete)
    assert error.value.status == 404


@pytest.mark.anyio
@pytest.mark.parametrize("state", ["readable", "scan", "changed", "implicit"])
async def test_pdf_lookup_followup_uses_only_the_selected_current_pdf(state):
    title = "交付纠纷.pdf"
    document = {
        "itemId": ITEM_ID, "title": title, "documentType": "case",
        "revision": "current", "pdfVersion": "pdf-current",
        "blocks": [{"id": "p000003-1", "page": 3, "section": "第 3 页", "text": QUOTE}],
    }
    history = [
        {"role": "user", "status": "complete", "content": "查找交付纠纷资料"},
        {
            "role": "assistant", "status": "complete", "kind": "library_lookup",
            "content": "找到一份资料。", "requestId": "prior",
            "sources": [{"itemId": ITEM_ID, "title": title, "page": 1}],
        },
    ]
    question = QUESTION
    if state == "implicit":
        history[0].update(id="user:prior", content="这份文书约定的保修期是什么？")
        history[1].update(kind="library_document", content="不要复用这条旧回答。")
        history[1]["sources"][0]["section"] = "保修期"
        question = "这份文书的保修期有效期多久？"
    operations = []

    class Repository:
        def begin_turn(self, _chat_id, _message, _request_id, **_):
            return {"messages": history + [{}, {}]}, None

        def finish_turn(self, _chat_id, result, **_):
            if state == "changed":
                assert result["kind"] == "error" and not result["sources"]
            return {"messages": history}

    class Provider:
        def public(self):
            return {"configured": True}

        async def complete(self, messages):
            if not operations:
                operations.append("plan")
                return '{"mode":"document"}'
            payload = json.loads(messages[-1]["content"])
            if "scopedFollowup" in payload:
                operations.append("rewrite")
                assert payload["scopedFollowup"] == {
                    "question": "那有效期多久？",
                    "recentTurns": [{"question": history[0]["content"], "sections": ["保修期"]}],
                }
                return json.dumps({"question": question})
            operations.append("answer")
            assert payload["question"] == question
            (hit,) = payload["evidence"]
            assert hit["text"] == QUOTE
            return json.dumps({
                "answer": "验收和付款纠纷。",
                "citations": [{"chunkId": hit["chunkId"], "quote": QUOTE}],
            })

    def read_detail(item_id):
        assert item_id == ITEM_ID
        operations.append("detail")
        return {"item": {"id": item_id, "title": title, "fileType": "application/pdf"}, "content": None}

    def snapshot(query, *, item_id):
        assert item_id == ITEM_ID and query == question
        operations.append("retrieve")
        documents = [] if state == "scan" else [document]
        return {"scope": "selected-pdf", "selection": "scope", "documents": documents}

    def validate(documents):
        assert documents == [document]
        if state == "changed" and "answer" in operations:
            raise ServiceError(409, "资料已变化。")

    agent = ChatAgent(Repository(), Provider(), material_reader=read_detail,
                      library_snapshot=snapshot, library_validate=validate)
    if state == "changed":
        with pytest.raises(ServiceError) as error:
            await agent.execute("chat", QUESTION, "current-request")
        assert error.value.status == 409
        return

    message = "那有效期多久？" if state == "implicit" else QUESTION
    result = (await agent.execute("chat", message, "current-request"))["result"]
    assert result["materialContext"] == {"id": ITEM_ID, "kind": "library", "title": title}
    assert result["kind"] == "library_document"
    if state == "scan":
        assert operations == ["plan", "detail", "retrieve"]
        assert result["sources"] == [] and "没有可读取的正文" in result["text"]
        return
    assert operations == ["plan", "detail", *(["rewrite"] if state == "implicit" else []), "retrieve", "answer"]
    assert result["documentContext"] == {"revision": "current", "blockIds": ["p000003-1"]}
    (source,) = result["sources"]
    assert (source["itemId"], source["page"], source["pdfVersion"]) == (ITEM_ID, 3, "pdf-current")
