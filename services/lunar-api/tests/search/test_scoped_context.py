"""Check same-material follow-up resolution and current-version RAG evidence."""

import json

import pytest

from lunar_api.common.errors import ServiceError
from lunar_api.services.search.chat import ChatAgent
from lunar_api.services.search.scoped_context import recent_scope_turns, resolve_scope_question

ITEM = "b123456789ab"
OTHER_ITEM = "a123456789ab"
HISTORICAL = "采购付款原来应在验收后的二十日内办理。"
CURRENT = "采购付款应在验收合格后的十个工作日内办理。"


def exchange(request_id, item_id, question, *, complete=True):
    return [
        {
            "id": f"user:{request_id}",
            "role": "user",
            "status": "complete",
            "content": question,
            "libraryItemId": item_id,
        },
        {
            "id": f"assistant:{request_id}",
            "requestId": str(request_id),
            "role": "assistant",
            "status": "complete" if complete else "failed",
            "content": HISTORICAL,
            "sources": [
                {"itemId": item_id, "revision": "historical", "text": HISTORICAL, "section": "付款"},
                {"itemId": OTHER_ITEM, "section": "其他资料章节"},
            ],
        },
    ]


def test_implicit_scope_requires_one_unique_material_and_ignores_private_attachments():
    one = exchange("one", ITEM, "保修期从哪天开始？")
    multiple = exchange("many", ITEM, "比较这两份合同")
    private = exchange("private", ITEM, "私人附件的问题")
    for user, _ in (one, multiple, private):
        user.pop("libraryItemId")
    one[1]["sources"].pop()
    private[1]["sources"].pop()
    private[0]["attachmentId"] = "upload"
    assert recent_scope_turns(one + multiple + private, ITEM) == [
        {"question": "保修期从哪天开始？", "sections": ["付款"]}
    ]


def test_context_keeps_only_recent_completed_questions_in_the_selected_scope():
    messages = [message for i in range(8) for message in exchange(i, ITEM, f"问题{i}")]
    messages += exchange("other", OTHER_ITEM, "其他资料") + exchange(
        "failed", ITEM, "失败的问题", complete=False
    )
    assert recent_scope_turns(messages, ITEM) == [
        {"question": f"问题{i}", "sections": ["付款"]} for i in range(4, 8)
    ]
    assert recent_scope_turns(messages + exchange("long", ITEM, "长" * 700), ITEM)[-1] == {
        "question": "长" * 640,
        "sections": ["付款"],
    }


@pytest.mark.anyio
@pytest.mark.parametrize("raw", [None, "malformed", '{"question":[]}', '{"question":""}'])
async def test_invalid_rewrite_falls_back(raw):
    async def complete(_messages):
        return raw

    original = "那有例外吗？"
    assert await resolve_scope_question(original, [], complete) == original


@pytest.mark.anyio
@pytest.mark.parametrize("error", [TimeoutError(), ServiceError(503, "模型不可用")])
async def test_unavailable_rewrite_falls_back(error):
    async def complete(_messages):
        raise error

    original = "那有例外吗？"
    assert await resolve_scope_question(original, [], complete) == original


@pytest.mark.anyio
@pytest.mark.parametrize("followup", [False, True])
async def test_chat_rewrites_scoped_followups_and_answers_from_current_evidence_only(followup):
    messages = exchange("other", OTHER_ITEM, "其他资料有何付款要求？")
    if followup:
        messages += exchange("previous", ITEM, "这份采购资料约定了什么？")
    original = "那付款期限呢？" if followup else "采购付款期限是什么？"
    standalone = "采购付款期限是什么？"
    operations, checked = [], []
    document = {
        "itemId": ITEM,
        "title": "采购管理制度",
        "revision": "current",
        "documentType": "business",
        "blocks": [{"id": "b1", "text": CURRENT, "section": "付款"}],
    }

    class Repository:
        def begin_turn(self, _chat_id, question, request_id, *, library_item_id, **_):
            assert library_item_id == ITEM
            return {"messages": messages + exchange(request_id, ITEM, question)}, None

        def finish_turn(self, _chat_id, _result, **_):
            return {"messages": messages}

    class Provider:
        def public(self):
            return {"configured": True}

        async def complete(self, prompts):
            payload = json.loads(prompts[-1]["content"])
            if "scopedFollowup" in payload:
                assert payload == {
                    "scopedFollowup": {
                        "question": original,
                        "recentTurns": [{"question": "这份采购资料约定了什么？", "sections": ["付款"]}],
                    }
                }
                operations.append("rewrite")
                return json.dumps({"question": standalone}, ensure_ascii=False)
            operations.append("answer")
            assert payload["question"] == standalone
            (evidence,) = payload["evidence"]
            assert evidence["text"] == CURRENT
            return json.dumps(
                {
                    "answer": "验收合格后的十个工作日。",
                    "citations": [{"chunkId": evidence["chunkId"], "quote": CURRENT}],
                },
                ensure_ascii=False,
            )

    def snapshot(question, *, item_id):
        assert item_id == ITEM and question == standalone
        operations.append("retrieve")
        return {"scope": "current-selected-item", "documents": [document], "selection": "scope"}

    result = await ChatAgent(
        Repository(), Provider(), library_snapshot=snapshot, library_validate=checked.append
    ).execute("conversation", original, "current-request", library_item_id=ITEM)

    assert operations == (["rewrite"] if followup else []) + ["retrieve", "answer"]
    assert result["result"]["calls"] == (2 if followup else 1)
    assert result["result"]["task"]["question"] == original
    assert checked == [[document]] * 3
    (source,) = result["result"]["sources"]
    assert (source["itemId"], source["revision"], source["text"]) == (ITEM, "current", CURRENT)
