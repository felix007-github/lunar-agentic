import json
from contextlib import closing
from unittest.mock import patch
from uuid import uuid4

import httpx
from lunar_api.storage.database import DBConnection, PostgresDatabase

from tests.applications.search import create_app
from tests.database import Repository
from tests.search import recorded_executions
from tests.search.fixtures import REPLY, AssistantChatTestCase


class ChatTests(AssistantChatTestCase):
    async def create(self):
        response = await self.client.post("/api/legal/conversations", json={})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()["id"]

    async def send(self, cid, message, request_id=None, **kwargs):
        return await self.client.post(
            "/api/legal/chat",
            json={
                "conversationId": cid,
                "message": message,
                "requestId": request_id or str(uuid4()),
            },
            **kwargs,
        )

    async def test_followup_uses_prior_turns_and_persists_conversation(self):
        cid = await self.create()
        question = "接下来请用中文回答。"
        first = await self.send(cid, question)
        self.assertEqual(first.status_code, 200, first.text)
        second = await self.send(cid, "把刚才的内容简短一点。")
        self.assertEqual(second.status_code, 200, second.text)
        self.assertEqual(second.json()["result"]["previousRequestId"], first.json()["result"]["id"])
        planner = json.loads(self.provider.calls[-1][-1]["content"])
        self.assertEqual(planner["history"][0]["content"], question)
        self.assertEqual(planner["history"][1]["content"], REPLY)
        self.assertEqual(len(second.json()["conversation"]["messages"]), 4)
        self.assertEqual(len(Repository(self.repository.path).conversation(cid)["messages"]), 4)
        self.assertEqual(len(self.provider.calls), 2)

    async def test_html_attachment_events_are_kept_in_conversation_history(self):
        cid = await self.create()
        first = await self.send(cid, "请沿用本轮的要求。")
        self.assertEqual(first.status_code, 200, first.text)
        self.repository.attach_citation(cid, "citation-test", "sample.html", "识别文件引用")
        second = await self.send(cid, "把刚才的内容再简短一点。")
        self.assertEqual(second.status_code, 200, second.text)
        self.assertEqual(second.json()["result"]["previousRequestId"], first.json()["result"]["id"])
        messages = second.json()["conversation"]["messages"]
        self.assertEqual(len(messages), 6)
        self.assertEqual(messages[2]["citationDocumentId"], "citation-test")
        self.assertEqual(messages[3]["citationDocumentId"], "citation-test")

    async def test_other_conversation_does_not_inherit_prior_turns(self):
        first = await self.create()
        self.assertEqual((await self.send(first, "只有这个对话可见的问题。")).status_code, 200)
        second = await self.create()
        response = await self.send(second, "把刚才的内容简短一点。")
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIsNone(response.json()["result"].get("previousRequestId"))
        self.assertEqual(json.loads(self.provider.calls[-1][-1]["content"])["history"], [])

    async def test_greeting_persists_reply_and_request_history_is_read_only(self):
        cid, request_id = await self.create(), str(uuid4())
        denied = await self.send(
            cid, "你好", request_id, headers={"Origin": "http://127.0.0.1:4317"}
        )
        self.assertEqual(denied.status_code, 403, denied.text)
        response = await self.send(cid, "你好", request_id)
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()["result"]
        self.assertEqual(result["kind"], "reply")
        self.assertEqual(result["calls"], 1)
        self.assertEqual(result["sources"], [])
        self.assertEqual([step["kind"] for step in result["trace"]], ["understand_question"])
        self.assertEqual(recorded_executions(Repository(self.repository.path)), [result])
        saved = await self.client.get("/api/legal/chat/requests/" + request_id)
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(saved.json(), response.json()["conversation"])
        self.assertEqual(
            (await self.client.get("/api/legal/chat/requests/unknown")).status_code, 404
        )
        self.assertEqual(len(self.provider.calls), 1)

    async def test_duplicate_request_does_not_call_model_twice(self):
        cid, request_id = await self.create(), str(uuid4())
        first = await self.send(cid, "你好", request_id)
        self.assertEqual(first.status_code, 200, first.text)
        again = await self.send(cid, "你好", request_id)
        self.assertTrue(again.json()["cached"])
        self.assertEqual(len(self.provider.calls), 1)
        self.assertEqual(first.json()["result"], again.json()["result"])
        self.assertEqual((await self.send(cid, "另一个问题", request_id)).status_code, 409)

    async def test_legacy_history_migrates_once_before_old_links_are_read(self):
        current_id = await self.create()
        current_reply = await self.send(current_id, "已经关联到会话的请求")
        self.assertEqual(current_reply.status_code, 200, current_reply.text)
        current = current_reply.json()
        first = {
            "id": "legacy-search-000",
            "task": {"question": "检索以前的资料。"},
            "text": "已保存的检索总结。",
            "summary": {"conclusion": "已保存的检索总结。", "points": [], "limitations": ""},
            "sources": [{"id": "historical-source", "title": "已归档资料"}],
            "skillId": "legal-skill-v1",
            "retrieval": {
                "mode": "lexical",
                "fallbackReason": "vector-index-deferred",
                "indexId": "historical-index",
            },
        }
        first_created = "2026-11-21T00:00:00.000Z"
        first_chat_id = "history:" + first["id"]
        legacy_rows = [
            (
                f"legacy-search-{index:03}",
                f"2026-11-21T00:{index // 60:02}:{index % 60:02}.000Z",
                json.dumps({**first, "id": f"legacy-search-{index:03}"}),
            )
            for index in range(130)
        ]
        history_ids = ["history:" + identifier for identifier, _, _ in reversed(legacy_rows)]
        conversation_ids = set(history_ids) | {current_id}
        with closing(self.repository.connect()) as db, db:
            # Recreate the persisted migration state of a workspace from before v2.
            db.execute("DELETE FROM schema_migrations WHERE version=2")
            db.executemany("INSERT INTO executions VALUES (?, ?, 'public', ?)", legacy_rows)
            db.execute(
                "INSERT INTO executions VALUES (?, ?, 'private', ?)",
                ("private-legacy", first_created, "{}"),
            )

        old_database = self.repository.database
        database = self.enterContext(
            closing(PostgresDatabase(old_database.dsn, old_database.schema_prefix))
        )
        repository = Repository(database)
        migration_record = "SELECT applied_at FROM schema_migrations WHERE version=2"
        with closing(repository.connect()) as db:
            applied = db.execute(migration_record).fetchone()
            self.assertIsNotNone(applied)
            self.assertEqual(
                {row[0] for row in db.execute("SELECT id FROM conversations")}, conversation_ids
            )
            self.assertEqual(
                db.execute("SELECT COUNT(*) FROM chat_turns WHERE status='complete'").fetchone()[0],
                len(conversation_ids),
            )
        self.assertEqual(repository.execution(first["id"]), first)

        client = await self.enterAsyncContext(
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=create_app(repository, self.provider)),
                base_url="http://127.0.0.1:4321",
            )
        )
        generation = database.write_generation
        with patch.object(
            DBConnection,
            "begin_write",
            side_effect=AssertionError("History reads must be read-only"),
        ):
            state = await client.get("/api/legal/state")
            response = await client.get("/api/legal/chat/requests/" + first["id"])
            direct = await client.get("/api/legal/conversations/" + first_chat_id)
            linked = await client.get("/api/legal/chat/requests/" + current["result"]["id"])
            private = await client.get("/api/legal/chat/requests/private-legacy")
        self.assertEqual(database.write_generation, generation)
        self.assertEqual(state.status_code, 200, state.text)
        self.assertEqual(
            [chat["id"] for chat in state.json()["conversations"] if chat["id"] != current_id],
            history_ids,
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(direct.status_code, 200, direct.text)
        self.assertEqual(private.status_code, 404, private.text)
        first_chat = response.json()
        self.assertEqual(direct.json(), first_chat)
        self.assertEqual(first_chat["id"], first_chat_id)
        self.assertEqual(first_chat["createdAt"], first_created)
        self.assertEqual(first_chat["updatedAt"], first_created)
        messages = first_chat["messages"]
        self.assertEqual([message["role"] for message in messages], ["user", "assistant"])
        self.assertEqual(messages[0]["content"], first["task"]["question"])
        self.assertEqual(messages[1]["content"], first["text"])
        self.assertEqual(messages[1]["summary"], first["summary"])
        self.assertEqual(messages[1]["sources"], first["sources"])
        self.assertEqual(
            messages[1]["retrieval"], {"mode": "lexical", "fallbackReason": "vector-index-deferred"}
        )
        self.assertEqual(linked.status_code, 200, linked.text)
        self.assertEqual(linked.json(), current["conversation"])
        self.assertEqual(len(self.provider.calls), 1)

        with closing(PostgresDatabase(database.dsn, database.schema_prefix)) as restarted:
            after_restart = Repository(restarted)
            with closing(after_restart.connect()) as db:
                self.assertEqual(db.execute(migration_record).fetchone(), applied)
                self.assertEqual(
                    db.execute("SELECT COUNT(*) FROM conversations").fetchone()[0],
                    len(conversation_ids),
                )
            self.assertEqual(after_restart.for_request(first["id"]), first_chat)

    async def test_failed_reply_is_persisted_with_partial_trace(self):
        cid = await self.create()

        async def invalid(_messages):
            return '{"mode":"invalid"}'

        self.provider.complete = invalid
        response = await self.send(cid, "你好")
        self.assertEqual(response.status_code, 502, response.text)
        chat = self.repository.conversation(cid)
        self.assertEqual(chat["messages"][-1]["status"], "failed")
        pending = recorded_executions(self.repository)
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["traceCoverage"], "partial")
        self.assertEqual(pending[0]["kind"], "error")

    async def test_restart_marks_incomplete_turn_failed_without_model_retry(self):
        cid, request_id = await self.create(), str(uuid4())
        self.repository.begin_turn(cid, "尚未完成的问题", request_id)
        async with self.app.router.lifespan_context(self.app):
            chat = self.repository.conversation(cid)
            self.assertEqual(chat["messages"][-1]["status"], "failed")
            self.assertEqual(
                (await self.client.get("/api/legal/chat/requests/" + request_id)).json(), chat
            )
        self.assertEqual(self.provider.calls, [])

    async def test_invalid_message_does_not_create_partial_turn(self):
        cid = await self.create()
        self.assertEqual((await self.send(cid, "")).status_code, 400)
        self.assertEqual((await self.send(cid, "x" * 6001)).status_code, 400)
        self.assertEqual(self.repository.conversation(cid)["messages"], [])
