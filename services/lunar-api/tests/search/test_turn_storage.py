import copy
import json
import unittest
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import psycopg

from lunar_api.common.errors import ServiceError
from lunar_api.common.execution_log import LOGGER_NAME
from tests.database import Repository
from tests.search import recorded_executions


class ChatTurnStorageTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.repository = Repository(self.directory / "search-store")

    def prepare(self, failed=False, cancelled=False, *, library_item_id=None):
        cid, request_id = self.repository.create_conversation()["id"], str(uuid4())
        self.repository.begin_turn(
            cid, "请回答我的问题。", request_id, library_item_id=library_item_id
        )
        answer = "回复失败。" if failed else "已完成。"
        return cid, {
            "id": request_id,
            "conversationId": cid,
            "summary": {"conclusion": answer, "points": [], "limitations": ""},
            "sources": [],
            "trace": [{"kind": "understand_question", "status": "error" if failed else "success"}],
            "text": answer,
            "kind": "error" if failed else "reply",
            "calls": 1,
            "cancelled": cancelled,
        }

    def test_saved_library_scope_survives_reload_and_replaying_does_not_change_it(self):
        item_id = "a123456789ab"
        cid, result = self.prepare(library_item_id=item_id)
        self.repository.finish_turn(cid, result)
        reloaded = Repository(self.repository.path)
        self.assertEqual(reloaded.conversation(cid)["libraryItemId"], item_id)

        for current in (None, "b123456789ab"):
            reloaded.set_library_scope(cid, current)
            request_reader = Repository(self.repository.path)
            for lookup in (request_reader.cached_turn, request_reader.begin_turn):
                saved_chat, saved_result = lookup(
                    cid, "请回答我的问题。", result["id"], library_item_id=item_id
                )
                self.assertEqual(saved_chat["libraryItemId"], current)
                self.assertEqual(saved_chat["messages"][0]["libraryItemId"], item_id)
                self.assertEqual(saved_result, result)
            self.assertEqual(request_reader.for_request(result["id"])["libraryItemId"], current)
            self.assertEqual(request_reader.conversation(cid)["libraryItemId"], current)

    def test_legacy_library_scope_comes_only_from_the_last_actual_question(self):
        item_id = "a123456789ab"
        cid, result = self.prepare(library_item_id=item_id)
        conversation = self.repository.finish_turn(cid, result)
        conversation.pop("libraryItemId")
        with self.repository.transaction() as db:
            db.execute(
                "UPDATE conversations SET data=? WHERE id=?", (json.dumps(conversation), cid)
            )

        self.assertEqual(self.repository.conversation(cid)["libraryItemId"], item_id)
        attached = self.repository.attach_citation(cid, "upload", "test.html")
        self.assertIsNone(attached["libraryItemId"])
        self.assertIsNone(self.repository.conversation(cid)["libraryItemId"])
        self.assertIsNone(self.repository.for_request(result["id"])["libraryItemId"])

        self.repository.begin_turn(cid, "普通问题", str(uuid4()))
        self.assertIsNone(self.repository.conversation(cid)["libraryItemId"])

    def test_conversation_revision_tracks_history_and_metadata_in_legacy_records(self):
        cid, result = self.prepare()
        self.assertEqual(self.repository.conversation(cid)["revision"], 1)
        chat = self.repository.finish_turn(cid, result)
        self.assertEqual(chat["revision"], 2)
        self.assertEqual(self.repository.finish_turn(cid, result)["revision"], 2)

        chat.pop("revision")
        with self.repository.transaction() as db:
            db.execute("UPDATE conversations SET data=? WHERE id=?", (json.dumps(chat), cid))
        self.assertEqual(self.repository.for_request(result["id"])["revision"], 0)

        attached = self.repository.attach_citation(cid, "upload", "test.html")
        self.assertEqual(attached["revision"], 1)
        self.assertEqual(self.repository.attach_citation(cid, "upload", "test.html"), attached)
        renamed = self.repository.rename_conversation(cid, "更新后的会话")
        self.assertEqual(renamed["revision"], 2)
        scoped = self.repository.set_library_scope(cid, None)
        self.assertEqual(scoped["revision"], 3)
        self.assertEqual(scoped["updatedAt"], renamed["updatedAt"])
        self.assertEqual(self.repository.set_library_scope(cid, None), scoped)

        cancelled = str(uuid4())
        self.repository.begin_turn(cid, "取消的问题", cancelled)
        self.repository.fail_cancelled_turn(cid, cancelled)
        self.assertEqual(self.repository.conversation(cid)["revision"], 5)
        self.repository.begin_turn(cid, "重启中断的问题", str(uuid4()))
        self.repository.interrupt_chat_turns()
        self.assertEqual(self.repository.conversation(cid)["revision"], 7)

    def test_execution_logs_correlate_request_and_exclude_private_content(self):
        private = "private-gateway-response-placeholder"
        with self.assertLogs(LOGGER_NAME, level="INFO") as captured:
            cid, result = self.prepare(failed=True)
            result["text"] = private
            result["trace"][0].update(durationMs=22, input={"prompt": private})
            self.repository.finish_turn(cid, result, failed=True)
            self.repository.finish_turn(cid, result, failed=True)
        events = [json.loads(record.getMessage()) for record in captured.records]
        self.assertEqual({item["requestId"] for item in events}, {result["id"]})
        self.assertEqual({item["conversationId"] for item in events}, {cid})
        self.assertEqual(
            [item["event"] for item in events],
            ["request.started", "step.finished", "request.finished"],
        )
        self.assertEqual(events[1]["step"], "understand_question")
        self.assertEqual(events[1]["durationMs"], 22)
        self.assertEqual(events[-1]["status"], "failed")
        self.assertNotIn(private, "\n".join(captured.output))

    def test_terminal_commit_is_idempotent_and_conflicting_results_cannot_overwrite_it(self):
        for failed in (False, True):
            with self.subTest(failed=failed):
                pending_before = len(recorded_executions(self.repository))
                cid, result = self.prepare(failed=failed)
                committed = self.repository.finish_turn(cid, result, failed=failed)
                expected = self.repository.execution(result["id"])
                reloaded = Repository(self.repository.path)
                retry = copy.deepcopy(result)
                retry.pop("executionKind", None)
                self.assertEqual(reloaded.finish_turn(cid, retry, failed=failed), committed)
                self.assertEqual(len(recorded_executions(reloaded)), pending_before + 1)
                for changed, changed_failed in (
                    ({**result, "text": "另一个结果。"}, failed),
                    (result, not failed),
                ):
                    with self.assertRaises(ServiceError) as raised:
                        reloaded.finish_turn(cid, copy.deepcopy(changed), failed=changed_failed)
                    self.assertEqual(raised.exception.status, 409)
                self.assertEqual(reloaded.execution(result["id"]), expected)
                self.assertEqual(reloaded.conversation(cid), committed)
                self.assertEqual(len(recorded_executions(reloaded)), pending_before + 1)

    def test_reusing_request_ids_preserves_conversation_and_legacy_execution_conflicts(self):
        chat_id, result = self.prepare()
        self.repository.finish_turn(chat_id, result)
        other = self.repository.create_conversation()
        legacy_id = str(uuid4())
        with self.repository.transaction() as db:
            db.execute(
                "INSERT INTO executions (id,created_at,kind,data) VALUES (?,?,'public','{}')",
                (legacy_id, other["createdAt"]),
            )
        for lookup in (self.repository.cached_turn, self.repository.begin_turn):
            for target, request_id, reason, status in (
                (other["id"], result["id"], "其他消息", 409),
                (other["id"], legacy_id, "另一条业务记录", 409),
                (str(uuid4()), legacy_id, "会话不存在", 404),
            ):
                with self.subTest(lookup=lookup.__name__, reason=reason):
                    with self.assertRaisesRegex(ServiceError, reason) as raised:
                        lookup(target, "请回答我的问题。", request_id)
                    self.assertEqual(raised.exception.status, status)
        with self.assertRaises(ServiceError) as raised:
            self.repository.finish_turn(other["id"], result)
        self.assertEqual(raised.exception.status, 409)
        self.assertEqual(self.repository.conversation(other["id"]), other)
        self.assertEqual(self.repository.execution(result["id"]), result)

    def test_failure_during_execution_insert_rolls_back_every_part_of_terminal_commit(self):
        cid, result = self.prepare()
        request_id = result["id"]
        before = self.repository.conversation(cid)
        with closing(self.repository.connect()) as db, db:
            db.executescript("""
                CREATE FUNCTION reject_execution() RETURNS trigger AS $$
                BEGIN RAISE EXCEPTION 'test interrupted commit' USING ERRCODE='23514'; END;
                $$ LANGUAGE plpgsql;
                CREATE TRIGGER reject_execution BEFORE INSERT ON executions
                FOR EACH ROW EXECUTE FUNCTION reject_execution();
            """)
        with self.assertRaises(psycopg.errors.CheckViolation):
            self.repository.finish_turn(cid, result)
        self.assertEqual(self.repository.conversation(cid), before)
        self.assertEqual(recorded_executions(self.repository), [])
        with self.assertRaises(ServiceError) as raised:
            self.repository.execution(request_id)
        self.assertEqual(raised.exception.status, 404)
        with closing(self.repository.connect()) as db, db:
            self.assertEqual(
                db.execute("SELECT status FROM chat_turns WHERE id=?", (request_id,)).fetchone(),
                ("pending",),
            )
            db.execute("DROP TRIGGER reject_execution ON executions")
        self.repository.finish_turn(cid, result)
        self.assertEqual(self.repository.conversation(cid)["messages"][-1]["status"], "complete")
        self.assertEqual(len(recorded_executions(self.repository)), 1)

    def test_cancelled_turn_stays_failed_after_restart(self):
        cid, result = self.prepare(failed=True, cancelled=True)
        self.repository.finish_turn(cid, result, failed=True)
        self.repository.interrupt_chat_turns()
        self.assertEqual(self.repository.conversation(cid)["messages"][-1]["status"], "failed")
        self.assertTrue(self.repository.execution(result["id"])["cancelled"])
        self.repository.finish_turn(cid, copy.deepcopy(result), failed=True)
        self.assertEqual(len(recorded_executions(self.repository)), 1)

    def test_history_and_cached_turn_preserve_only_index_availability_fallbacks(self):
        pending = {"mode": "lexical", "fallbackReason": "vector-index-pending"}
        deferred = {"mode": "lexical", "fallbackReason": "vector-index-deferred"}
        partial = {**pending, "mode": "hybrid", "vectorCoverage": "partial"}
        for retrieval, expected in (
            ({**pending, "indexId": "private-index-id"}, pending),
            (deferred, deferred),
            ({**pending, "mode": "hybrid"}, None),
            ({**pending, "fallbackReason": "vector-index-build-failed"}, None),
            ({"mode": "lexical", "fallbackReason": "vector-search-timeout"}, None),
            (
                {
                    "mode": "hybrid",
                    "vectorCoverage": "partial",
                    "vectorFallbackReason": "vector-index-pending",
                },
                partial,
            ),
            (
                {
                    "mode": "lexical",
                    "fallbackReason": "pageindex_no_verified_answer",
                    "vectorFallbackReason": "vector-index-pending",
                },
                pending,
            ),
        ):
            with self.subTest(retrieval=retrieval):
                cid, result = self.prepare()
                result["retrieval"] = retrieval
                self.repository.finish_turn(cid, result)
                reloaded = Repository(self.repository.path)
                cached, _ = reloaded.cached_turn(cid, "请回答我的问题。", result["id"])
                assert cached == reloaded.for_request(result["id"])
                assert cached["messages"][-1].get("retrieval") == expected
