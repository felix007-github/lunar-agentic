"""Verify manual gating, local-only inputs, and the saved answer round trip."""

import asyncio
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from runpy import run_path
from types import SimpleNamespace
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
BUSINESS = run_path(str(SCRIPTS / "eval_data_bank_business.py"))


class BusinessRunnerTests(unittest.TestCase):
    def test_business_requires_explicit_live_or_validate_only(self):
        result = subprocess.run(
            [sys.executable, str(SCRIPTS / "evaluate_rag.py"), "--suite", "business"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("require --suite business --mode live", result.stderr)

    def test_path_cannot_escape_local_eval_root(self):
        local_path = BUSINESS["local_path"]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve() / "local"
            with patch.dict(local_path.__globals__, {"LOCAL_ROOT": root}):
                self.assertEqual(local_path(root / "manifest.json"), root / "manifest.json")
                self.assertEqual(local_path(str(root / "manifest.json")), root / "manifest.json")
                with self.assertRaises(BUSINESS["EvaluationError"]):
                    local_path(root / ".." / "tracked.json")

    def test_index_wait_uses_the_existing_rpc_for_each_required_projection(self):
        class Client:
            payloads = []

            async def call(self, operation, payload, *, enforce_request_limit):
                self.payloads.append((operation, payload, enforce_request_limit))
                return {"status": "disabled" if payload["scope"] == "both" else "ready"}

        wait_for_indexes = BUSINESS["wait_for_indexes"]
        client = Client()
        catalog = SimpleNamespace(preindex=SimpleNamespace(client=client))
        prepared = {"with-supplement": [{"scope": "both"}, {"scope": "body"}], "empty": []}
        with patch.dict(
            wait_for_indexes.__globals__, {"index_payloads": lambda _, key: prepared[key]}
        ):
            report = asyncio.run(wait_for_indexes(catalog, list(prepared), 2))
        self.assertEqual(report["statuses"], {"with-supplement": "disabled", "empty": "no-text"})
        self.assertEqual(
            client.payloads,
            [
                ("search.library_preindex", {"scope": "both"}, True),
                ("search.library_preindex", {"scope": "body"}, True),
            ],
        )

    def test_case_records_actual_mode_and_verifies_the_observed_conversation(self):
        class Response:
            status_code = 200

            def __init__(self, value):
                self.value = value

            def json(self):
                return self.value

        class Client:
            answer = {
                "summary": {"conclusion": "test"},
                "sources": [],
                "retrieval": {"mode": "hybrid"},
            }

            async def post(self, path, json, headers=None):
                self.request = json
                if headers:
                    receipt = {key: json[key] for key in ("conversationId", "requestId")}
                    response = Response({})
                    response.text = "event: done\r\ndata: " + dumps(receipt) + "\r\n\r\n"
                    return response
                return Response(
                    {"cached": True, "conversation": {"id": "same"}, "result": self.answer}
                )

            async def get(self, path):
                message = {
                    **self.answer,
                    "role": "assistant",
                    "requestId": self.request["requestId"],
                    "status": "complete",
                }
                return Response({"id": "same", "messages": [message]})

        dumps = json.dumps
        case = {"query": "Question", "catalog": [], "rpc": []}
        asyncio.run(BUSINESS["ask_case"](Client(), case, "same", 2))
        self.assertEqual(case["conversationId"], "same")
        self.assertEqual(case["actualRetrievalMode"], "hybrid")
        self.assertTrue(case["replayWasCached"])
        self.assertEqual(
            case["savedTurn"],
            {"present": True, "status": "complete", "sameSummary": True, "sameCitations": True},
        )


if __name__ == "__main__":
    unittest.main()
