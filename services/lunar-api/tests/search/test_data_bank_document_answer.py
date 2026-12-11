"""Grounded answers over the current authorized Data Bank body."""

import asyncio
import json

import pytest

from lunar_api.common.errors import ServiceError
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
