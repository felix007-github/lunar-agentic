import copy
import shutil
import unittest
from contextlib import closing
from pathlib import Path
from uuid import uuid4

import httpx

from lunar_api.loop.api.application import create_app
from lunar_api.loop.review.fixtures import sample_record
from lunar_api.loop.review.repository import ReviewRepository
from lunar_api.loop.storage.store import Store


class NoAI:
    def public(self):
        return {"configured": False, "model": "review-test-no-model"}

    async def answer_once(self, _messages):
        raise AssertionError("Review must never call a model")


class ReviewTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(__file__).resolve().parents[1] / ".cache" / "review-tests"
        self.directory = self.root / str(uuid4())
        self.store = Store(self.directory)
        self.app = create_app(self.store, NoAI())
        self.repo = self.app.state.loop.reviews
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://127.0.0.1:4319",
                                       headers={"Origin": "http://127.0.0.1:5100"})

    async def asyncTearDown(self):
        await self.app.state.loop.evolution.close()
        await self.client.aclose()
        self.assertEqual(self.directory.resolve().parent, self.root.resolve())
        shutil.rmtree(self.directory)

    async def ingest(self, data=None):
        response = await self.client.post('/api/rsi/review/import', json=data or sample_record())
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["case"]

    def review(self, **changes):
        return {"expectedRevision": 0, "verdict": "issue", "reviewer": "测试审核员", "issues": ["retrieval_scope"],
                "targets": [{"requestId": "synthetic-request-1", "stepId": "search"}],
                "evidence": "用户要求甲地区、2024 年以后，搜索却使用乙地区、2020 年起。", "suggestion": "传递限制条件并核对结果。",
                "expectedBehavior": "搜索参数保留地区和起始年份，引用结果符合两项限制。", **changes}

    async def test_import_deduplicates_and_never_mutates_online_chat(self):
        before = copy.deepcopy(self.store.state)
        item = await self.ingest()
        again = await self.client.post('/api/rsi/review/import', json=sample_record())
        self.assertFalse(again.json()["created"])
        self.assertEqual(again.json()["case"]["id"], item["id"])
        self.assertEqual(self.store.state, before)
        self.assertEqual(Store(self.directory).state, before)
        self.assertEqual(ReviewRepository(self.store.path).detail(item["id"])["fingerprint"], item["fingerprint"])
        queue = (await self.client.get('/api/rsi/review')).json()["cases"]
        self.assertEqual(queue[0]["coverage"], "partial")
        self.assertNotIn("messages", queue[0])

    async def test_changed_same_source_does_not_overwrite_evidence(self):
        item = await self.ingest()
        changed = sample_record(); changed["messages"][0]["content"] = "变更后的问题"
        response = await self.client.post('/api/rsi/review/import', json=changed)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.repo.detail(item["id"])["messages"], item["messages"])

    async def test_optional_execution_metadata_preserves_historical_steps_and_survives_reload(self):
        value = sample_record()
        execution = {"engine": "langgraph", "graph": "legal-search/v1", "version": "1.2.22"}
        value["turns"][0]["execution"] = execution
        item = await self.ingest(value)
        self.assertEqual(item["turns"][0]["execution"], execution)
        self.assertEqual(item["turns"][0]["steps"], value["turns"][0]["steps"])
        self.assertNotIn("execution", item["turns"][1])
        reopened = ReviewRepository(self.store.path).detail(item["id"])
        self.assertEqual(reopened["turns"], item["turns"])

    async def test_invalid_execution_metadata_is_rejected_atomically(self):
        execution = {"engine": "langgraph", "graph": "legal-search/v1", "version": "1.2.22"}
        variants = [None, [], "langgraph", {},
                    {**execution, "engine": "other"}, {**execution, "graph": "other"},
                    {**execution, "version": None}, {**execution, "version": 1},
                    {**execution, "version": ""}, {**execution, "version": " 1.2.22"},
                    {**execution, "version": "1.2.22\n"}, {**execution, "version": "1" * 81},
                    {key: value for key, value in execution.items() if key != "version"},
                    {**execution, "extra": "not part of the contract"}]
        for execution in variants:
            with self.subTest(execution=execution):
                value = sample_record(); value["turns"][0]["execution"] = execution
                response = await self.client.post('/api/rsi/review/import', json=value)
                self.assertEqual(response.status_code, 400, response.text)
        self.assertEqual(self.repo.listing(), [])

    async def test_invalid_references_duplicate_steps_and_false_completeness_rejected_atomically(self):
        original = sample_record()
        variants = []
        bad = copy.deepcopy(original); bad["turns"][0]["userMessageId"] = "missing"; variants.append(bad)
        bad = copy.deepcopy(original); bad["turns"][0]["userMessageId"] = []; variants.append(bad)
        bad = copy.deepcopy(original); bad["turns"][0]["steps"].append(bad["turns"][0]["steps"][0]); variants.append(bad)
        bad = copy.deepcopy(original); bad["turns"][0]["steps"] = []; variants.append(bad)
        bad = copy.deepcopy(original); bad["turns"][0]["steps"][0]["durationMs"] = -1; variants.append(bad)
        bad = copy.deepcopy(original); bad["messages"][1]["id"] = "u1"; variants.append(bad)
        for value in variants:
            response = await self.client.post('/api/rsi/review/import', json=value)
            self.assertEqual(response.status_code, 400, response.text)
        self.assertEqual(self.repo.listing(), [])

    async def test_missing_trace_is_explicit_and_can_be_reviewed_as_insufficient(self):
        value = sample_record(); value["turns"] = []
        item = await self.ingest(value)
        self.assertEqual(self.repo.listing()[0]["coverage"], "missing")
        response = await self.client.post(f'/api/rsi/review/cases/{item["id"]}/reviews', json=self.review(
            verdict="insufficient", issues=["trace_missing"], targets=[], evidence="没有实际检索参数，无法判断限制何时丢失。"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["review"]["verdict"], "insufficient")

    async def test_review_versions_and_stale_submission_cannot_overwrite(self):
        item = await self.ingest(); path = f'/api/rsi/review/cases/{item["id"]}/reviews'
        first = await self.client.post(path, json=self.review())
        self.assertEqual(first.status_code, 200)
        self.assertEqual((await self.client.post(path, json=self.review(evidence="旧标签页的提交"))).status_code, 409)
        second = await self.client.post(path, json=self.review(expectedRevision=1, reviewer="复核员", evidence="复核后仍确认地区与年份不符。"))
        data = second.json()
        self.assertEqual(data["revision"], 2)
        self.assertEqual([r["reviewer"] for r in data["audits"]], ["复核员", "测试审核员"])
        self.assertEqual(data["messages"], item["messages"])
        reopened = ReviewRepository(self.store.path).detail(item["id"])
        self.assertEqual(reopened["audits"], data["audits"])

    async def test_issue_requires_evidence_and_cannot_mark_unknown_request(self):
        item = await self.ingest(); path = f'/api/rsi/review/cases/{item["id"]}/reviews'
        for value in (self.review(evidence=""), self.review(issues=[]), self.review(verdict=[]),
                      self.review(targets=[{"requestId": "other-request", "stepId": "search"}]), self.review(verdict="pass")):
            response = await self.client.post(path, json=value)
            self.assertEqual(response.status_code, 400)
        self.assertEqual(self.repo.detail(item["id"])["revision"], 0)

    async def test_regression_pins_review_and_trace_snapshot_without_executing(self):
        item = await self.ingest(); path = f'/api/rsi/review/cases/{item["id"]}'
        self.assertEqual((await self.client.post(path+'/regressions', json={"expectedRevision": 0})).status_code, 400)
        await self.client.post(path+'/reviews', json=self.review())
        first = await self.client.post(path+'/regressions', json={"expectedRevision": 1})
        regression = first.json()["regression"]
        self.assertEqual(regression["executionStatus"], "not_run")
        self.assertEqual(regression["turns"], item["turns"])
        self.assertEqual(regression["sourceFingerprint"], item["fingerprint"])
        repeated = await self.client.post(path+'/regressions', json={"expectedRevision": 1})
        self.assertEqual(repeated.json()["regression"]["id"], regression["id"])
        await self.client.post(path+'/reviews', json=self.review(expectedRevision=1, expectedBehavior="新预期"))
        self.assertEqual((await self.client.post(path+'/regressions', json={"expectedRevision": 1})).status_code, 409)
        saved = (await self.client.get('/api/rsi/review/regressions/'+regression["id"])).json()
        self.assertEqual(saved["reviewRevision"], 1)
        self.assertNotEqual(saved["expectedBehavior"], "新预期")

    async def test_capture_uses_saved_snapshots_and_does_not_invent_search_or_durations(self):
        chat = self.store.state["conversations"][0]
        chat["messages"] = [{"id": "u", "role": "user", "content": "解释记忆"}, {"id": "a", "role": "assistant", "status": "complete", "content": "回答", "model": "old-model",
                             "trace": {"messages": [{"role": "user", "content": "实际请求"}], "version": 2, "recall": {"mode": "off"}, "memoryDecisions": []}}]
        self.store.save(); before = copy.deepcopy(self.store.state)
        response = await self.client.post('/api/rsi/review/capture', json={"conversationId": chat["id"]})
        self.assertEqual(response.status_code, 201, response.text)
        item = response.json()["case"]
        self.assertEqual(item["turns"][0]["coverage"], "partial")
        self.assertEqual([s["kind"] for s in item["turns"][0]["steps"]], ["memory", "generation"])
        self.assertIsNone(item["turns"][0]["steps"][1]["durationMs"])
        self.assertEqual(item["turns"][0]["steps"][1]["input"]["messages"], chat["messages"][1]["trace"]["messages"])
        self.assertEqual(self.store.state, before)
        self.assertFalse((await self.client.post('/api/rsi/review/capture', json={"conversationId": chat["id"]})).json()["created"])

    async def test_empty_capture_and_spoofed_local_source_rejected(self):
        chat = self.store.state["conversations"][0]
        self.assertEqual((await self.client.post('/api/rsi/review/capture', json={"conversationId": chat["id"]})).status_code, 400)
        value = sample_record(); value["source"]["kind"] = "local_chat"
        self.assertEqual((await self.client.post('/api/rsi/review/import', json=value)).status_code, 400)

    async def test_full_reset_clears_review_and_regression_tables(self):
        item = await self.ingest(); path = f'/api/rsi/review/cases/{item["id"]}'
        await self.client.post(path+'/reviews', json=self.review())
        rid = (await self.client.post(path+'/regressions', json={"expectedRevision": 1})).json()["regression"]["id"]
        self.assertEqual((await self.client.post('/api/rsi/reset')).status_code, 200)
        self.assertEqual(self.repo.listing(), [])
        self.assertEqual((await self.client.get('/api/rsi/review/regressions/'+rid)).status_code, 404)

    async def test_origin_and_unknown_records(self):
        response = await self.client.post('/api/rsi/review/import', json=sample_record(), headers={"Origin": "https://other.example"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual((await self.client.get('/api/rsi/review/cases/missing')).status_code, 404)
        self.assertEqual((await self.client.get('/api/rsi/review/regressions/missing')).status_code, 404)

    async def test_review_reset_failure_rolls_back_chat_and_strategy_transaction(self):
        item = await self.ingest()
        before = copy.deepcopy(self.store.state)
        head = self.app.state.loop.evolution.repository.head()
        with closing(self.repo.connect()) as db, db:
            db.execute("CREATE TRIGGER block_review_reset BEFORE DELETE ON review_cases BEGIN SELECT RAISE(ABORT,'review reset failure'); END;")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app, raise_app_exceptions=False),
                                     base_url='http://127.0.0.1:4319', headers={'Origin': 'http://127.0.0.1:5100'}) as client:
            self.assertEqual((await client.post('/api/rsi/reset')).status_code, 500)
        self.assertEqual(self.store.state, before)
        self.assertEqual(Store(self.directory).state, before)
        self.assertEqual(self.app.state.loop.evolution.repository.head(), head)
        self.assertEqual(self.repo.detail(item["id"])["fingerprint"], item["fingerprint"])
