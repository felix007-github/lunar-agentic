import asyncio
import json
import unittest
from uuid import uuid4

import pytest
from starlette.requests import ClientDisconnect

from lunar_api.api.search import stream as stream_module
from lunar_api.api.search.stream import _completion_receipt, chat_response
from lunar_api.common.concurrency import ConversationLocks
from lunar_api.common.errors import ServiceError
from lunar_api.common.execution_log import LOGGER_NAME
from lunar_api.services.search.chat import ChatAgent
from lunar_api.services.search.projection import AnswerProjection
from tests.search import recorded_executions
from tests.search.fixtures import AssistantChatTestCase, REPLY


@pytest.mark.anyio
@pytest.mark.parametrize("outcome", ["delta", "cached", "error"])
async def test_stream_timing_uses_only_nonblank_reply_text(caplog, monkeypatch, outcome):
    now = 100
    monkeypatch.setattr(stream_module, "perf_counter", lambda: now)

    class Worker:
        async def execute(self, *_args, emit, **_kwargs):
            await emit("stage", {"text": "private-stage"})
            await emit("delta", {"text": " \t\n"})
            if outcome == "error":
                raise ServiceError(502, "private-error")
            if outcome == "delta":
                await emit("delta", {"text": "private-answer"})
            return {
                "cached": outcome == "cached",
                "conversation": {
                    "id": "chat",
                    "messages": [
                        {
                            "requestId": "request",
                            "role": "assistant",
                            "status": "complete",
                            "content": "private-answer",
                        }
                    ],
                },
            }

    locks = ConversationLocks()
    actor = {"id": "user", "storagePrefix": "workspace"}
    async with locks.hold("chat") as lease:
        response = await chat_response(
            Worker(),
            "chat",
            "private-question",
            "request",
            lease=lease,
            actor=actor,
            reauthenticate=lambda: actor,
        )
    packets = response.body_iterator
    with caplog.at_level("INFO", logger=LOGGER_NAME):
        now = 100.005
        assert (await anext(packets)).startswith("event: stage\n")
        now = 100.010
        assert (await anext(packets)).startswith("event: delta\n")
        if outcome == "delta":
            now = 100.020
            assert "private-answer" in await anext(packets)
        now = 100.030
        terminal = await anext(packets)
        assert terminal.startswith("event: error\n" if outcome == "error" else "event: done\n")
        with pytest.raises(StopAsyncIteration):
            await anext(packets)

    finished = json.loads(caplog.records[-1].getMessage())
    assert finished["event"] == "stream.finished"
    assert finished["requestId"] == "request"
    assert finished["conversationId"] == "chat"
    assert finished["serverTotalMs"] == 30
    if outcome == "error":
        assert finished["status"] == "failed"
        assert "serverFirstReplyMs" not in finished
    else:
        assert finished["status"] == "completed"
        assert finished["serverFirstReplyMs"] == (20 if outcome == "delta" else 30)
        assert finished["cached"] is (outcome == "cached")
    assert "private-" not in caplog.text
    assert not locks.locked("chat")


@pytest.mark.anyio
async def test_failed_asgi_send_finishes_cancelled_stream(caplog):
    stopped = asyncio.Event()

    class Worker:
        async def execute(self, *_args, emit, **_kwargs):
            try:
                await emit("stage", {"text": "private-stage"})
                await asyncio.Event().wait()
            finally:
                stopped.set()

    async def send(message):
        if message["type"] == "http.response.body":
            raise OSError("closed socket")

    locks = ConversationLocks()
    async with locks.hold("chat") as lease:
        response = await chat_response(Worker(), "chat", "question", "request", lease=lease)
    with caplog.at_level("INFO", logger=LOGGER_NAME), pytest.raises(ClientDisconnect):
        await response({"type": "http", "asgi": {"spec_version": "2.4"}}, None, send)
    finished = json.loads(caplog.records[-1].getMessage())
    assert finished["event"] == "stream.finished"
    assert finished["status"] == "cancelled"
    assert "serverFirstReplyMs" not in finished
    assert stopped.is_set()
    assert not locks.locked("chat")


class ProjectionTests(unittest.TestCase):
    def test_byte_sized_json_fragments_and_escapes(self):
        answer = '中文 "引号"\n换行 🧠'
        raw = json.dumps({"mode": "reply", "content": answer})
        projection = AnswerProjection()
        self.assertEqual("".join(projection.feed(char) for char in raw), answer)

    def test_reply_and_routing_fields(self):
        projection = AnswerProjection()
        self.assertEqual(projection.feed('{"mode":"library_material","query":"合同 付款"}'), "")
        projection = AnswerProjection()
        self.assertEqual(projection.feed('```json\n{"content":"你好","mode":"reply"}\n```'), "你好")

    def test_completion_receipt_only_exposes_the_matching_saved_message(self):
        message = {
            "id": "assistant:request",
            "requestId": "request",
            "role": "assistant",
            "status": "complete",
            "content": "已核对的回答",
            "retrieval": {"mode": "lexical", "fallbackReason": "vector-index-pending"},
            "attachmentContext": {
                "id": "attachment",
                "filename": "report.html",
                "revision": 2,
                "blockIds": ["b1"],
            },
        }
        result = {
            "cached": True,
            "conversation": {
                "id": "conversation",
                "messages": [
                    {**message, "raw": "private"},
                    {**message, "requestId": "latest", "content": "另一轮回复"},
                ],
            },
        }
        assert _completion_receipt(result, "conversation", "request")["assistantMessage"] == message
        for chat_id, request_id in (("unrelated", "request"), ("conversation", "unrelated")):
            assert _completion_receipt(result, chat_id, request_id) == {
                "conversationId": chat_id,
                "requestId": request_id,
                "cached": True,
            }
        result["conversation"]["messages"][0]["content"] = "大" * 700_000
        assert "assistantMessage" not in _completion_receipt(result, "conversation", "request")

    def test_inline_revision_proof_requires_the_latest_uncached_turn(self):
        user = {"id": "user:request", "role": "user", "content": "当前问题"}
        answer = {
            "id": "assistant:request",
            "role": "assistant",
            "requestId": "request",
            "status": "complete",
            "content": "已保存的回答",
        }
        conversation = {"id": "conversation", "revision": 4, "messages": [user, answer]}
        result = {"cached": False, "conversation": conversation}
        receipt = _completion_receipt(result, "conversation", "request")
        assert receipt["previousConversationRevision"] == 2
        assert receipt["conversationRevision"] == 4

        for cached, history in ((True, [user, answer]), (False, [user, answer, user])):
            receipt = _completion_receipt(
                {"cached": cached, "conversation": {**conversation, "messages": history}},
                "conversation",
                "request",
            )
            assert receipt["assistantMessage"] == answer
            assert "previousConversationRevision" not in receipt
            assert "conversationRevision" not in receipt

        answer["content"] = "大" * 700_000
        receipt = _completion_receipt(result, "conversation", "request")
        assert receipt == {"conversationId": "conversation", "requestId": "request", "cached": False}


class StreamTests(AssistantChatTestCase):
    async def test_sse_endpoint_delivers_validated_answers_and_caches_retry(self):
        async def stream(messages):
            raw = await self.provider.complete(messages)
            for char in raw:
                yield char

        self.provider.stream = stream
        cid = self.repository.create_conversation()["id"]
        payload = {"conversationId": cid, "requestId": str(uuid4()), "message": "你好"}
        headers = {"Accept": "text/event-stream"}
        response = await self.client.post("/api/legal/chat", json=payload, headers=headers)
        self.assertEqual(response.status_code, 200)
        self.assertIn("text/event-stream", response.headers["content-type"])
        events = []
        for part in response.text.strip().split("\n\n"):
            name, data = part.splitlines()
            events.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
        text = "".join(value["text"] for kind, value in events if kind == "delta")
        self.assertEqual(text, REPLY)
        kind, value = events[-1]
        self.assertEqual(kind, "done")
        self.assertEqual(
            {key: value[key] for key in ("conversationId", "requestId", "cached")},
            {"conversationId": cid, "requestId": payload["requestId"], "cached": False},
        )
        saved = await self.client.get("/api/legal/chat/requests/" + payload["requestId"])
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json()["messages"][-1]["content"], REPLY)
        self.assertEqual(saved.json()["messages"][-1]["status"], "complete")
        self.assertNotIn("assistantMessage", value)
        self.assertEqual(len(self.provider.calls), 1)
        again = await self.client.post("/api/legal/chat", json=payload, headers=headers)
        self.assertIn('"cached": true', again.text)
        json_replay = await self.client.post("/api/legal/chat", json=payload)
        self.assertEqual(json_replay.json()["conversation"], saved.json())
        self.assertEqual(json_replay.json()["result"]["text"], REPLY)
        self.assertEqual(len(self.provider.calls), 1)

    async def test_completion_receipt_does_not_include_long_conversation(self):
        chat = self.repository.create_conversation()
        history = [
            {
                "id": f"history-{index}",
                "role": "assistant",
                "status": "complete",
                "content": "旧" * 5000,
            }
            for index in range(410)
        ]
        chat["messages"] = history
        data = json.dumps(chat, ensure_ascii=False)
        self.assertGreater(len(data), 2_000_000)
        with self.repository.transaction() as db:
            db.execute("UPDATE conversations SET data=? WHERE id=?", (data, chat["id"]))
        payload = {"conversationId": chat["id"], "requestId": str(uuid4()), "message": "你好"}
        response = await self.client.post(
            "/api/legal/chat", json=payload, headers={"Accept": "text/event-stream"}
        )
        self.assertEqual(response.status_code, 200)
        final = response.text.strip().split("\n\n")[-1]
        self.assertTrue(final.startswith("event: done\n"))
        self.assertLess(len(final), 4096)
        receipt = json.loads(final.split("data: ", 1)[1])
        self.assertEqual(
            {key: receipt[key] for key in ("conversationId", "requestId", "cached")},
            {"conversationId": chat["id"], "requestId": payload["requestId"], "cached": False},
        )
        saved = (await self.client.get("/api/legal/chat/requests/" + receipt["requestId"])).json()
        self.assertEqual(saved["messages"][:-2], history)
        self.assertEqual(saved["messages"][-1]["content"], REPLY)

    async def test_inline_completion_rechecks_the_session_and_workspace(
        self,
    ):
        actor = {"id": "user", "storagePrefix": "workspace"}
        for current in (None, {**actor, "storagePrefix": "other"}, actor):
            with self.subTest(current=current):
                chat_id = self.repository.create_conversation()["id"]
                request_id = str(uuid4())
                locks = ConversationLocks()
                worker = ChatAgent(self.repository, self.provider)

                def reauthenticate():
                    saved = self.repository.for_request(request_id)["messages"][-1]
                    self.assertEqual(saved["status"], "complete")
                    return current

                async with locks.hold(chat_id) as lease:
                    response = await chat_response(
                        worker,
                        chat_id,
                        "你好",
                        request_id,
                        lease=lease,
                        actor=actor,
                        reauthenticate=reauthenticate,
                    )
                packets = [packet async for packet in response.body_iterator]
                receipt = json.loads(packets[-1].split("data: ", 1)[1])
                self.assertEqual(receipt["requestId"], request_id)
                if current == actor:
                    self.assertEqual(receipt["previousConversationRevision"], 0)
                    self.assertEqual(receipt["conversationRevision"], 2)
                    self.assertEqual(
                        receipt["assistantMessage"],
                        self.repository.for_request(request_id)["messages"][-1],
                    )
                else:
                    self.assertNotIn("assistantMessage", receipt)
                    self.assertNotIn("previousConversationRevision", receipt)
                    self.assertNotIn("conversationRevision", receipt)

    async def test_delta_arrives_before_model_finishes_and_disconnect_cancels(self):
        gate, closed = asyncio.Event(), asyncio.Event()

        async def stream(_messages):
            try:
                yield '{"mode":"reply","content":"正在生成'
                await gate.wait()
                yield '完成"}'
            finally:
                closed.set()

        self.provider.stream = stream
        cid = self.repository.create_conversation()["id"]
        locks = ConversationLocks()
        worker = ChatAgent(self.repository, self.provider)
        async with locks.hold(cid) as lease:
            response = await chat_response(worker, cid, "你好", str(uuid4()), lease=lease)
        iterator = response.body_iterator
        try:
            for _ in range(10):
                chunk = await asyncio.wait_for(anext(iterator), 1)
                if "event: delta" in chunk:
                    self.assertIn("正在生成", chunk)
                    break
            else:
                self.fail("No incremental answer delivered")
            self.assertFalse(gate.is_set())
            self.assertTrue(locks.locked(cid))
        finally:
            await iterator.aclose()
        self.assertTrue(closed.is_set())
        self.assertFalse(locks.locked(cid))
        self.assertEqual(self.repository.conversation(cid)["messages"][-1]["status"], "failed")
        self.assertIn(
            "正在生成", recorded_executions(self.repository)[0]["trace"][0]["output"]["raw"]
        )

    async def test_invalid_final_output_is_error_and_does_not_save_preview(self):
        async def stream(_messages):
            yield '{"mode":"reply","content":"未校验预览'

        self.provider.stream = stream
        cid = self.repository.create_conversation()["id"]
        headers = {"Accept": "text/event-stream"}
        response = await self.client.post(
            "/api/legal/chat",
            json={"conversationId": cid, "requestId": str(uuid4()), "message": "你好"},
            headers=headers,
        )
        self.assertIn("event: delta", response.text)
        self.assertIn("event: error", response.text)
        self.assertNotIn("event: done", response.text)
        chat = self.repository.conversation(cid)
        self.assertEqual(chat["messages"][-1]["status"], "failed")
        self.assertNotEqual(chat["messages"][-1]["content"], "未校验预览")

        async def good_reply(_messages):
            yield '{"mode":"reply","content":"你好"}'

        # An error must release the service lock for the next request.
        self.provider.stream = good_reply
        result = await self.client.post(
            "/api/legal/chat",
            json={"conversationId": cid, "requestId": str(uuid4()), "message": "你好"},
            headers=headers,
        )
        self.assertIn("event: done", result.text)
