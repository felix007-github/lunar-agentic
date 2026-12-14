import asyncio
import json
import unittest
from uuid import uuid4

from lunar_api.api.search.stream import chat_response
from lunar_api.common.concurrency import ConversationLocks
from lunar_api.services.search.chat import ChatAgent
from lunar_api.services.search.projection import AnswerProjection
from tests.search import recorded_executions
from tests.search.fixtures import AssistantChatTestCase, REPLY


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
            value, {"conversationId": cid, "requestId": payload["requestId"], "cached": False}
        )
        saved = await self.client.get("/api/legal/chat/requests/" + payload["requestId"])
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json()["messages"][-1]["content"], REPLY)
        self.assertEqual(saved.json()["messages"][-1]["status"], "complete")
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
        receipt = json.loads(final.split("data: ", 1)[1])
        self.assertEqual(
            receipt,
            {"conversationId": chat["id"], "requestId": payload["requestId"], "cached": False},
        )
        saved = (await self.client.get("/api/legal/chat/requests/" + receipt["requestId"])).json()
        self.assertEqual(saved["messages"][:-2], history)
        self.assertEqual(saved["messages"][-1]["content"], REPLY)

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
