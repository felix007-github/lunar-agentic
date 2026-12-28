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

    def prepare(self, failed=False, cancelled=False):
        cid, request_id = self.repository.create_conversation()["id"], str(uuid4())
        self.repository.begin_turn(cid, "请回答我的问题。", request_id)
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
        for retrieval, expected in (
            ({**pending, "indexId": "private-index-id"}, pending),
            (deferred, deferred),
            ({**pending, "mode": "hybrid"}, None),
            ({**pending, "fallbackReason": "vector-index-build-failed"}, None),
            ({"mode": "lexical", "fallbackReason": "vector-search-timeout"}, None),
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
