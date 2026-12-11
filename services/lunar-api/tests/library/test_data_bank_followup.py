"""Exercise saved Assistant references against authorized Data Bank and attachment text."""

import json
from uuid import uuid4

import pytest

from lunar_api.app import create_app
from lunar_api.common.errors import ServiceError
from lunar_api.config import Settings
from lunar_api.services.search.planning import validate_plan
from tests.database import TestClient, database_for
from tests.library.test_data_bank_contract_chat import register, upload

ENTITY = "栖原软件工作室"
LOOKUP = f"{ENTITY}，有和它相关的纠纷列出来"
FOLLOWUP = "具体是啥纠纷啊"
TITLE = "软件实施交付纠纷案例文书"
SECTION = "争议焦点"
FACTS = "双方争议在于软件交付迟延与验收条件是否成就。"
ATTACHMENT = "同一会话的其他文件.html"
ATTACHMENT_FACTS = "本附件仅记载办公设备的购置。"


class SourceModel:
    endpoint = "https://model.example.test"

    def __init__(self):
        self.plans = []
        self.reads = []

    def public(self):
        return {"configured": True}

    async def complete(self, messages):
        payload = json.loads(messages[-1]["content"])
        if "message" in payload:
            self.plans.append(payload)
            if payload["message"] == LOOKUP:
                return json.dumps({"mode": "library_lookup", "term": ENTITY})
            assert payload["message"] == FOLLOWUP
            assert payload["materials"]
            return json.dumps({"mode": "document"})

        assert payload["question"] == FOLLOWUP
        document = payload["document"]
        facts = ATTACHMENT_FACTS if payload["filename"] == ATTACHMENT else FACTS
        assert not (ATTACHMENT_FACTS in document and FACTS in document)
        line = next(line for line in document.splitlines() if facts in line)
        block = line.split("]", 1)[0].removeprefix("[")
        self.reads.append((payload["question"], payload["filename"]))
        return json.dumps({"content": facts, "blockIds": [block]})


def _client(settings, database, model):
    app = create_app(
        settings,
        overrides={
            "database": database,
            "search_provider": model,
        },
    )
    return TestClient(app, base_url="http://127.0.0.1:8000")


def _open_chat(client, headers):
    response = client.post("/api/legal/conversations", headers=headers, json={})
    assert response.status_code == 200, response.text
    return response.json()["id"]


def _post(client, headers, chat, question, **fields):
    return client.post(
        "/api/legal/chat",
        headers=headers,
        json={"conversationId": chat, "message": question, "requestId": str(uuid4()), **fields},
    )


def _result(response):
    assert response.status_code == 200, response.text
    return response.json()["result"]


def _assert_grounded_case(result, identifier, title):
    assert result["kind"] == "library_document"
    assert result["materialContext"] == {"kind": "library", "id": identifier, "title": title}
    assert result["summary"]["conclusion"] == FACTS
    (source,) = result["sources"]
    assert source["itemId"] == identifier
    assert source["title"] == title
    assert source["section"] == SECTION
    assert source["text"] == FACTS
    assert source["location"]["matchCount"] == 1


def test_document_plan_only_accepts_known_materials_and_existing_focus():
    known = "314159265358"
    explicit = {"mode": "document", "materialId": known}
    continued = {"mode": "document", "usePreviousMaterial": True}
    assert validate_plan({"mode": "document"}, material_ids=[known]) == {"mode": "document"}
    assert validate_plan(explicit, material_ids=[known]) == explicit
    assert validate_plan(continued, material_ids=[known], has_previous_material=True) == continued

    with pytest.raises(ServiceError):
        validate_plan({**explicit, "materialId": "111111111111"}, material_ids=[known])
    with pytest.raises(ServiceError):
        validate_plan(continued, material_ids=[known])


def test_lookup_context_reads_the_case_and_resumes_a_mixed_choice_after_restart(tmp_path):
    settings = Settings(data_dir=tmp_path / "documents", env_file=None, environ={})
    database = database_for(tmp_path / "database")
    model = SourceModel()
    with _client(settings, database, model) as client:
        owner = register(client, "owner")
        reader = register(client, "reader")
        case = upload(
            client,
            owner,
            TITLE,
            "case",
            f"<h1>{TITLE}</h1><p>当事人之一为{ENTITY}。</p><h2>{SECTION}</h2><p>{FACTS}</p>",
        )
        chat = _open_chat(client, reader)
        lookup = _result(_post(client, reader, chat, LOOKUP))
        assert lookup["kind"] == "library_lookup"
        assert lookup["total"] == 1
        (match,) = lookup["sources"]
        assert match["itemId"] == case
        assert match["title"].removesuffix(".html") == TITLE
        assert FACTS not in match["text"]

        answered = _result(_post(client, reader, chat, FOLLOWUP))
        _assert_grounded_case(answered, case, match["title"])
        case_ref = answered["materialContext"]
        assert model.plans[-1]["materials"] == [case_ref]
        assert len(model.reads) == 1

        uploaded = client.post(
            "/api/citations/documents",
            headers=reader,
            files={"file": (ATTACHMENT, f"<p>{ATTACHMENT_FACTS}</p>".encode(), "text/html")},
            data={"conversationId": chat},
        )
        assert uploaded.status_code == 201, uploaded.text
        attachment = uploaded.json()["id"]
        ambiguous = _result(_post(client, reader, chat, FOLLOWUP))
        assert ambiguous["kind"] == "reply"
        assert not ambiguous["sources"]
        clarification = ambiguous["materialClarification"]
        assert clarification == {
            "questionMessageId": "user:" + ambiguous["id"],
            "options": [case_ref, {"kind": "attachment", "id": attachment, "title": ATTACHMENT}],
        }
        other = _open_chat(client, reader)
        rejected = _post(client, reader, other, "第2份", clarificationRequestId=ambiguous["id"])
        assert rejected.status_code == 409, rejected.text
        assert len(model.reads) == 1

    with _client(settings, database, model) as client:
        saved = client.get(f"/api/legal/conversations/{chat}", headers=reader)
        assert saved.status_code == 200, saved.text
        assert saved.json()["messages"][-1]["materialClarification"] == clarification
        invalid = _result(_post(client, reader, chat, "第三份"))
        assert invalid["materialClarification"] == clarification
        stale = _post(client, reader, chat, "第2份", clarificationRequestId=ambiguous["id"])
        assert stale.status_code == 409, stale.text

        selected = _result(
            _post(client, reader, chat, "第2份", clarificationRequestId=invalid["id"])
        )
        assert selected["kind"] == "document"
        assert selected["summary"]["conclusion"] == ATTACHMENT_FACTS
        assert selected["attachmentContext"]["id"] == attachment
        assert model.reads[-1] == (FOLLOWUP, ATTACHMENT)

        another_choice = _result(_post(client, reader, chat, FOLLOWUP))
        assert len(model.reads) == 2
        case_answer = _result(
            _post(client, reader, chat, "第1份", clarificationRequestId=another_choice["id"])
        )
        _assert_grounded_case(case_answer, case, match["title"])
        latest = client.get(f"/api/legal/chat/requests/{case_answer['id']}", headers=reader)
        assert latest.status_code == 200, latest.text
        assert latest.json()["messages"][-1]["sources"] == case_answer["sources"]
