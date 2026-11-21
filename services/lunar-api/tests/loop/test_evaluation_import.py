import json
import shutil
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx

from lunar_api.loop.api.application import create_app
from lunar_api.loop.evaluation.importer import prepare_import
from lunar_api.loop.evaluation.runner import SEED, SEED_TEXT
from lunar_api.loop.core.protocol import ServiceError
from lunar_api.loop.storage.store import Store
from tests.loop.test_services import FakeAI


def report():
    return {"schemaVersion": 1, "mode": "live", "createdAt": "2026-11-06", "suiteHash": "test", "model": "test-model",
            "results": [{"id": "extract_format", "name": "真实提取样例", "stage": "extraction",
                         "sourceMessages": [{"role": "user", "content": SEED_TEXT}],
                         "observation": {**SEED, "evidenceQuote": SEED_TEXT, "evidenceKind": "explicit", "confidence": .95},
                         "consolidation": {"outcome": "created"}},
                        {"id": "recall_paraphrase", "name": "回答对照", "stage": "recall",
                         "messages": [{"role": "user", "content": "什么是 Embedding？"}],
                         "memoryPolicy": {"version": 0, "memoryStates": [], "effectiveMemories": [
                             {"id": "format", "key": "response.format", "lesson": SEED["lesson"]}]},
                         "answers": {"baseline": "一段原始基线回答。", "withMemory": "- 要点一\n- 要点二\n- 要点三"}}]}


class EvaluationImportTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(__file__).resolve().parents[1] / ".cache" / "tests"
        self.directory = self.root / str(uuid4())
        self.store = Store(self.directory)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(self.store, FakeAI())),
                                       base_url="http://127.0.0.1:4319", headers={"Origin": "http://127.0.0.1:5000"})

    async def asyncTearDown(self):
        await self.client.aclose()
        self.assertEqual(self.directory.resolve().parent, self.root.resolve())
        shutil.rmtree(self.directory)

    async def test_import_is_isolated_preserves_answers_and_is_idempotent(self):
        plan = prepare_import(self.store.state, report(), "test/评测报告.json")
        self.assertEqual(len(plan["conversations"]), 2)
        self.assertEqual(len(self.store.state["conversations"]), 1)
        self.assertTrue(all(m["scope"] == "conversation" for m in plan["memories"]))
        for key, values in plan.items():
            self.store.state[key].extend(values)
        self.store.save()
        repeated = prepare_import(self.store.state, report(), "test/格式复核/评测报告.json")
        self.assertTrue(all(not values for values in repeated.values()))
        restored = Store(self.directory).state
        imported = restored["conversations"][-1]
        outputs = [m["content"] for m in imported["messages"] if m["role"] == "assistant"]
        self.assertEqual(outputs, ["一段原始基线回答。", "- 要点一\n- 要点二\n- 要点三"])
        self.assertFalse(any(m.get("autoMemory", {}).get("status") == "pending" for c in restored["conversations"] for m in c["messages"]))

    async def test_endpoint_imports_into_live_state_and_blocks_path_escape(self):
        folder = self.directory / ".cache" / "evaluations" / "test"
        folder.mkdir(parents=True)
        (folder / "report.json").write_text(json.dumps(report(), ensure_ascii=False), encoding="utf-8")
        with patch("lunar_api.loop.api.application.SERVICE_ROOT", self.directory):
            response = await self.client.post("/api/rsi/evaluations/import", json={"report": "test/report.json"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["imported"]["conversations"], 2)
            self.assertEqual(len((await self.client.get("/api/rsi/state")).json()["conversations"]), 3)
            invalid = await self.client.post("/api/rsi/evaluations/import", json={"report": "../../../.env"})
            self.assertEqual(invalid.status_code, 400)

    async def test_offline_artifacts_cannot_be_presented_as_real_model_outputs(self):
        data = report()
        data["mode"] = "offline"
        with self.assertRaises(ServiceError):
            prepare_import(self.store.state, data, "test")
