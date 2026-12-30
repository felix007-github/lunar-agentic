"""AI capabilities run without business repositories, PostgreSQL or source-file access."""

import asyncio
import json

import httpx
import pytest

from lunar_ai.app import create_app
from lunar_ai.client import AIClient
from lunar_ai.config import Settings
from lunar_ai.errors import AIServiceError
from lunar_ai.services.search.documents import CHUNK_SIZE

TOKEN = "search-capability-test-token-123456789"


class Model:
    def __init__(self):
        self.inputs = []

    async def complete(self, messages):
        self.inputs.append(messages)
        data = json.loads(messages[-1]["content"])
        if "evidence" in data:
            source = next(item for item in data["evidence"] if "保密" in item["text"])
            return json.dumps(
                {
                    "partyCitationIds": [],
                    "points": [{"text": "保密义务持续三年。", "citationIds": [source["id"]]}],
                },
                ensure_ascii=False,
            )
        return json.dumps({"content": "文档说明验收期限为十日。", "blockIds": ["b000001"]})


def run(tmp_path, operation):
    async def execute():
        model = Model()
        app = create_app(
            Settings(environ={"LUNAR_AI_TOKEN": TOKEN}, env_file=tmp_path / "absent.env"),
            overrides={"models": {"search": model}},
        )
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://ai"
        ) as transport:
            client = AIClient("http://ai", TOKEN, client=transport)
            return await operation(client, model)

    return asyncio.run(execute())


def test_contract_question_uses_authorized_snapshot_and_preserves_literal_citation(tmp_path):
    async def execute(client, model):
        result = await client.call(
            "search.contract_answer",
            {
                "contracts": [
                    {
                        "itemId": "0123456789ab",
                        "title": "技术合同",
                        "selectionKind": "id",
                        "blocks": [{"text": "保密义务持续三年。", "section": "保密"}],
                    }
                ],
                "company": "我方公司",
                "counterparty": "",
                "question": "保密期多久？",
                "aliases": {},
            },
        )
        assert result["_modelCalls"] == 1
        assert result["summary"]["points"][0]["text"] == "保密义务持续三年。"
        assert result["sources"][0]["itemId"] == "0123456789ab"
        assert result["sources"][0]["text"] == "保密义务持续三年。"
        assert "page" not in result["sources"][0] and "pdfVersion" not in result["sources"][0]
        assert len(model.inputs) == 1

    run(tmp_path, execute)


def test_pdf_contract_citation_uses_the_original_page_without_asking_the_model(tmp_path):
    async def execute(client, model):
        contract = {
            "itemId": "0123456789ab",
            "title": "技术合同",
            "selectionKind": "id",
            "pdfVersion": "pdf:current",
            "blocks": [
                {"text": "项目开发与交付。", "section": "", "page": 1},
                {"text": "保密义务持续三年。", "section": "保密", "page": 7},
            ],
        }
        result = await client.call(
            "search.contract_answer",
            {
                "contracts": [contract],
                "company": "我方公司",
                "counterparty": "",
                "question": "保密期多久？",
            },
        )
        (source,) = result["sources"]
        assert source["page"] == 7 and source["pdfVersion"] == contract["pdfVersion"]
        evidence = json.loads(model.inputs[0][-1]["content"])["evidence"]
        assert all("page" not in item and "pdfVersion" not in item for item in evidence)

    run(tmp_path, execute)


def test_pdf_lookup_uses_matched_page_for_repeated_text_and_none_for_name_only(tmp_path):
    async def execute(client, model):
        item = {
            "itemId": "0123456789ab",
            "title": "年度报告",
            "documentType": "report",
            "pdfVersion": "pdf:current",
            "matchedBlock": 1,
            "matchedTerm": "北辰",
            "blocks": [{"text": "北辰公司", "section": "", "page": page} for page in (2, 8)],
        }
        name = {
            "itemId": "0123456789ac",
            "title": "北辰附件.pdf",
            "documentType": "report",
            "matchedBlock": None,
        }
        result = await client.call(
            "search.material_answer",
            {"matches": {"items": [item, name], "total": 2}, "term": "北辰"},
        )
        body, title = result["sources"]
        assert body["page"] == 8 and body["pdfVersion"] == item["pdfVersion"]
        assert body["location"]["occurrence"] == 1
        assert "page" not in title and "pdfVersion" not in title
        assert model.inputs == []

    run(tmp_path, execute)


def test_attachment_answer_only_uses_supplied_content_and_revision(tmp_path):
    async def execute(client, model):
        result = await client.call(
            "search.document_answer",
            {
                "document": {
                    "id": "attachment",
                    "filename": "acceptance.html",
                    "revision": 7,
                    "blocks": [{"id": "b000001", "text": "验收期限为十日。", "heading": False}],
                },
                "attachment": {"id": "attachment", "filename": "acceptance.html"},
                "question": "验收期限？",
                "history": [],
                "memory": {},
            },
        )
        assert result["metadata"] == {
            "id": "attachment",
            "filename": "acceptance.html",
            "revision": 7,
            "blockIds": ["b000001"],
            "_modelCalls": 1,
        }
        assert "十日" in result["content"]
        assert "document" in json.loads(model.inputs[0][-1]["content"])

    run(tmp_path, execute)


def _document_arguments(blocks, *, revision="rev1"):
    return {
        "document": {
            "id": "d1",
            "filename": "document.html",
            "revision": revision,
            "blocks": blocks,
        },
        "attachment": {},
        "question": "合同内容？",
    }


@pytest.mark.parametrize(
    ("length", "model_output", "message"),
    [
        pytest.param(
            10, "invalid JSON", "模型没有返回有效 JSON，请重试。", id="short-invalid-json"
        ),
        pytest.param(
            CHUNK_SIZE * 2,
            "invalid JSON",
            "模型没有返回有效 JSON，请重试。",
            id="long-invalid-json",
        ),
        pytest.param(
            CHUNK_SIZE * 2, '{"notes":123}', "文档片段归纳失败，请重试。", id="long-invalid-notes"
        ),
    ],
)
def test_attachment_answer_reports_invalid_model_output(
    tmp_path, monkeypatch, length, model_output, message
):
    async def complete(self, messages):
        return model_output

    monkeypatch.setattr(Model, "complete", complete)

    async def execute(client, _model):
        with pytest.raises(AIServiceError) as error:
            await client.call(
                "search.document_answer",
                {
                    "document": {
                        "id": "attachment",
                        "filename": "acceptance.html",
                        "revision": 7,
                        "blocks": [{"id": "b000001", "text": "文" * length, "heading": False}],
                    },
                    "attachment": {"id": "attachment"},
                    "question": "文档说了什么？",
                    "history": [],
                    "memory": {},
                },
            )
        assert (error.value.status, error.value.code, error.value.message) == (
            502,
            "invalid-ai-output",
            message,
        )

    run(tmp_path, execute)


def test_plan_contract_and_material_routes_are_validated_in_engine(tmp_path):
    async def execute(client, model):
        messages = await client.call(
            "search.plan_messages",
            {
                "message": "查询资料",
                "history": [],
                "context": {"dataBankCompany": "月光公司", "dataBankMaterials": True},
            },
        )
        assert "library_contract" in messages[0]["content"]
        assert "library_lookup" in messages[0]["content"]
        value = await client.call(
            "search.validate_plan",
            {
                "value": {"mode": "library_lookup", "term": "北辰"},
                "options": {"material_question": "北辰相关资料"},
                "aliases": {},
            },
        )
        assert value == {"mode": "library_lookup", "term": "北辰"}
        with pytest.raises(AIServiceError) as error:
            await client.call(
                "search.validate_plan",
                {
                    "value": {"mode": "library_lookup", "term": "别的公司"},
                    "options": {"material_question": "北辰相关资料"},
                    "aliases": {},
                },
            )
        assert error.value.status == 502
        assert model.inputs == []

    run(tmp_path, execute)


@pytest.mark.parametrize(
    ("operation", "payload", "status", "code"),
    [
        ("search.contract_answer", {}, 422, "invalid-ai-request"),
        (
            "search.contract_answer",
            {
                "contracts": [
                    {
                        "itemId": "0123456789ab",
                        "title": "技术合同",
                        "selectionKind": "id",
                        "pdfVersion": "pdf:current",
                        "blocks": [{"text": "保密义务持续三年。", "section": "", "page": True}],
                    }
                ],
                "company": "我方公司",
                "counterparty": "",
                "question": "保密期多久？",
            },
            422,
            "invalid-ai-request",
        ),
        (
            "search.document_answer",
            _document_arguments([{"id": "b1", "text": [], "heading": False}]),
            422,
            "invalid-ai-request",
        ),
        (
            "search.document_answer",
            _document_arguments([{"id": "b1", "text": "", "heading": False}]),
            400,
            "invalid-ai-output",
        ),
        (
            "search.document_answer",
            _document_arguments([{"id": "b1", "text": "文", "heading": False}], revision=True),
            422,
            "invalid-ai-request",
        ),
        (
            "search.material_answer",
            {"matches": {"items": [{}], "total": 1}, "term": "合同"},
            422,
            "invalid-ai-request",
        ),
        (
            "search.material_answer",
            {"matches": {"items": [], "total": -1}, "term": "合同"},
            422,
            "invalid-ai-request",
        ),
        ("search.plan_messages", {"message": "合同", "context": 42}, 422, "invalid-ai-request"),
        ("search.validate_plan", {"value": {"mode": "unrecognized"}}, 502, "invalid-ai-output"),
    ],
)
def test_invalid_search_arguments_return_http_error_before_stream(
    tmp_path, operation, payload, status, code
):
    async def execute(client, model):
        async with client.client.stream(
            "POST",
            "/internal/execute",
            headers={"X-Lunar-AI-Token": TOKEN},
            json={"operation": operation, "payload": payload, "stream": True},
        ) as response:
            assert response.status_code == status
            assert response.headers["content-type"] == "application/json"
            await response.aread()
            assert response.json()["error"]["code"] == code
        assert model.inputs == []

    run(tmp_path, execute)
