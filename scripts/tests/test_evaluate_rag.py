"""RAG metrics keep stale citations, hidden gold labels and model claims separate."""

import asyncio
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from runpy import run_path

SCRIPT = Path(__file__).resolve().parents[1] / "evaluate_rag.py"
EVAL = run_path(str(SCRIPT))


def document(revision="v1"):
    return {
        "itemId": "example",
        "title": "Example",
        "revision": revision,
        "documentType": "report",
        "blocks": [{"id": "a", "text": "original evidence"}, {"id": "b", "text": "second"}],
    }


def hit(revision="v1", block_id="a"):
    return {
        "chunkId": "chunk",
        "itemId": "example",
        "revision": revision,
        "blockIds": [block_id],
        "text": "original evidence" if block_id == "a" else "second",
        "rank": 1,
    }


class RagEvaluationTests(unittest.TestCase):
    def test_recall_uses_current_evidence_and_penalizes_stale_hits(self):
        case = {"expected": [{"itemId": "example", "revision": "v1", "blockIds": ["a", "b"]}]}
        actual = EVAL["retrieval_metrics"](case, [document()], [hit("v0"), hit()], 2)
        self.assertEqual(actual["recallAtK"], 0.5)
        self.assertEqual(actual["documentRecallAtK"], 1)
        self.assertEqual(actual["reciprocalRank"], 0.5)
        self.assertEqual(actual["invalidHits"], 1)

    def test_citation_existence_does_not_imply_quote_or_semantic_support(self):
        case = {"expected": []}
        retrieval = {"hits": [hit()]}
        answer = {
            "summary": {"conclusion": "An unsupported claim"},
            "sources": [{"chunkId": "chunk", "quote": "invented quote"}],
        }
        actual = EVAL["answer_metrics"](case, [document()], retrieval, answer)
        self.assertEqual(actual["citationValidityRate"], 1)
        self.assertEqual(actual["verbatimSupportRate"], 0)
        self.assertIsNone(actual["semanticFaithfulness"])
        self.assertFalse(actual["abstained"])
        self.assertFalse(EVAL["answer_metrics"](case, [document()], retrieval, None)["evaluated"])
        answer["sources"] = [
            {
                "id": "rag:chunk",
                "itemId": "example",
                "revision": "v1",
                "blockIds": ["a"],
                "text": "original evidence",
            }
        ]
        self.assertEqual(
            EVAL["answer_metrics"](case, [document()], retrieval, answer)["verbatimSupportRate"],
            1,
        )

    def test_empty_sources_without_explicit_abstention_do_not_pass_negative(self):
        case = {"expected": [], "mustAbstain": True}
        fabricated = {
            "summary": {"conclusion": "The policy allows unlimited holidays."},
            "sources": [],
        }
        refused = {"summary": {"conclusion": "没有找到足够的原文依据。"}, "sources": []}
        self.assertFalse(EVAL["answer_metrics"](case, [], {}, fabricated)["abstentionCorrect"])
        self.assertTrue(EVAL["answer_metrics"](case, [], {}, refused)["abstentionCorrect"])

    def test_gold_labels_stay_out_of_retrieval_and_deletion_changes_snapshot(self):
        calls = []

        async def retrieve(scope, documents, query, limit):
            calls.append((scope, documents, query, limit))
            return {"mode": "lexical", "hits": [hit()] if documents else []}

        dataset = {
            "id": "test",
            "documents": [document()],
            "snapshots": {"deleted": {"remove": ["example"]}},
            "cases": [
                {
                    "id": "known",
                    "query": "Question",
                    "expected": [{"itemId": "example", "revision": "v1", "blockIds": ["a"]}],
                },
                {
                    "id": "gone",
                    "query": "Question",
                    "snapshot": "deleted",
                    "expected": [],
                    "forbiddenItemIds": ["example"],
                    "mustAbstain": True,
                },
            ],
        }
        report = asyncio.run(EVAL["evaluate"](dataset, retrieve, scope="eval-test"))
        self.assertTrue(report["passed"])
        self.assertEqual(report["metrics"]["recallAtK"], 1)
        self.assertFalse(report["generationEvaluated"])
        self.assertIsNone(report["metrics"]["unanswerableAbstentionAccuracy"])
        self.assertEqual(calls[0][1], [document()])
        self.assertEqual(calls[1][1], [])
        self.assertNotIn("expected", json.dumps(calls))

    def test_fallback_evidence_cannot_pass_or_inflate_the_requested_mode(self):
        async def retrieve(_scope, _documents, query, _limit):
            if query == "Fallback question":
                return {
                    "mode": "lexical",
                    "hits": [hit()],
                    "fallbackReason": "vector-search-timeout",
                }
            return {"mode": "hybrid", "hits": [hit(block_id="b")]}

        expected = [{"itemId": "example", "revision": "v1", "blockIds": ["a"]}]
        dataset = {
            "id": "test",
            "documents": [document()],
            "cases": [
                {
                    "id": "matched",
                    "query": "Hybrid question",
                    "expected": expected,
                    "tags": ["cross-language"],
                },
                {
                    "id": "fallback",
                    "query": "Fallback question",
                    "expected": expected,
                    "tags": ["cross-language", "cross-document"],
                },
            ],
        }
        report = asyncio.run(EVAL["evaluate"](dataset, retrieve, expected_mode="hybrid"))
        self.assertFalse(report["passed"])
        self.assertEqual(report["metrics"]["modeMatchedCases"], 1)
        self.assertEqual(report["metrics"]["fallbackCases"], 1)
        self.assertEqual(report["metrics"]["fallbackReasons"], {"vector-search-timeout": 1})
        self.assertEqual(report["metrics"]["actualModes"], {"hybrid": 1, "lexical": 1})
        self.assertEqual(report["metrics"]["recallAtK"], 0)
        self.assertEqual(report["metrics"]["mrr"], 0)
        fallback = report["cases"][1]
        self.assertEqual(fallback["status"], "fallback")
        self.assertEqual(fallback["expectedMode"], "hybrid")
        self.assertEqual(fallback["mode"], "lexical")
        self.assertEqual(fallback["fallbackReason"], "vector-search-timeout")
        self.assertEqual(fallback["retrieval"]["recallAtK"], 1)
        self.assertEqual(report["metricsByTag"]["cross-language"]["recallAtK"], 0)
        self.assertIsNone(report["metricsByTag"]["cross-document"]["recallAtK"])

    def test_missing_or_unknown_mode_cannot_pass_a_named_run(self):
        dataset = {
            "id": "test",
            "documents": [document()],
            "cases": [{"id": "case", "query": "Question", "expected": []}],
        }
        for actual_mode in (None, "unexpected"):
            with self.subTest(actual_mode=actual_mode):

                async def retrieve(*_args, mode=actual_mode):
                    return {"mode": mode, "hits": [hit()]}

                report = asyncio.run(EVAL["evaluate"](dataset, retrieve, expected_mode="lexical"))
                self.assertFalse(report["passed"])
                self.assertEqual(report["metrics"]["modeMatchedCases"], 0)
                self.assertEqual(report["cases"][0]["status"], "error")

    def test_partial_hybrid_preserves_per_case_results_outside_named_mode_scores(self):
        async def retrieve(_scope, _documents, query, _limit):
            if query == "Partial question":
                return {
                    "mode": "hybrid",
                    "vectorCoverage": "partial",
                    "vectorFallbackReason": "vector-index-pending",
                    "hits": [hit()],
                }
            return {"mode": "hybrid", "hits": [hit(block_id="b")]}

        async def answer(query, _retrieval):
            source = hit() if query == "Partial question" else hit(revision="stale")
            return {"sources": [source]}

        expected = [{"itemId": "example", "revision": "v1", "blockIds": ["a"]}]
        dataset = {
            "id": "test",
            "documents": [document()],
            "cases": [
                {"id": "warm", "query": "Warm question", "expected": expected},
                {"id": "partial", "query": "Partial question", "expected": expected},
            ],
        }
        report = asyncio.run(
            EVAL["evaluate"](dataset, retrieve, answer=answer, expected_mode="hybrid")
        )
        self.assertFalse(report["passed"])
        metrics = report["metrics"]
        self.assertEqual(metrics["modeMatchedCases"], 1)
        self.assertEqual(metrics["fallbackCases"], 1)
        self.assertEqual(metrics["partialHybridCases"], 1)
        self.assertEqual(metrics["actualModes"], {"hybrid": 2})
        self.assertEqual(metrics["vectorFallbackReasons"], {"vector-index-pending": 1})
        self.assertEqual(metrics["recallAtK"], 0)
        self.assertEqual(metrics["verbatimSupportRate"], 0)
        partial = report["cases"][1]
        self.assertEqual(partial["status"], "fallback")
        self.assertEqual(partial["mode"], "hybrid")
        self.assertNotIn("fallbackReason", partial)
        self.assertEqual(partial["retrieval"]["recallAtK"], 1)
        self.assertEqual(partial["answer"]["verbatimSupportRate"], 1)

    def test_offline_no_answer_fixture_is_separate_from_model_evidence(self):
        calls = []

        async def retrieve(_scope, _documents, query, _limit):
            return {"mode": "lexical", "hits": [hit()] if query == "Known question" else []}

        async def abstain(question, retrieval):
            calls.append((question, retrieval))
            return {"summary": {"conclusion": "没有找到足够的原文依据。"}, "sources": []}

        dataset = {
            "id": "test",
            "documents": [document()],
            "cases": [
                {
                    "id": "known",
                    "query": "Known question",
                    "expected": [{"itemId": "example", "revision": "v1", "blockIds": ["a"]}],
                },
                {
                    "id": "none",
                    "query": "Missing question",
                    "expected": [],
                    "mustAbstain": True,
                    "tags": ["unanswerable"],
                },
            ],
        }
        report = asyncio.run(
            EVAL["evaluate"](dataset, retrieve, expected_mode="lexical", fixture_abstention=abstain)
        )
        self.assertTrue(report["passed"])
        self.assertEqual(calls, [("Missing question", {"mode": "lexical", "hits": []})])
        self.assertTrue(report["cases"][1]["abstentionFixture"]["abstentionCorrect"])
        self.assertEqual(report["metrics"]["fixtureAbstentionAccuracy"], 1)
        self.assertEqual(report["metricsByTag"]["unanswerable"]["fixtureAbstentionAccuracy"], 1)
        self.assertFalse(report["generationEvaluated"])
        self.assertIsNone(report["metrics"]["unanswerableAbstentionAccuracy"])

    def test_candidate_scope_is_applied_after_snapshot_without_gold(self):
        calls = []
        distractor = {**document(), "itemId": "outside"}
        revised = document("v2")

        async def retrieve(_scope, documents, query, _limit):
            calls.append((documents, query))
            return {"mode": "pageindex", "hits": [hit("v2")]}

        dataset = {
            "id": "test",
            "documents": [document(), distractor],
            "snapshots": {"changed": {"replace": [revised]}},
            "cases": [
                {
                    "id": "scoped",
                    "query": "Which section?",
                    "expected": [{"itemId": "example", "revision": "v2", "blockIds": ["a"]}],
                    "snapshot": "changed",
                    "candidateItemIds": ["example"],
                }
            ],
        }
        report = asyncio.run(EVAL["evaluate"](dataset, retrieve, expected_mode="pageindex"))
        self.assertTrue(report["passed"])
        self.assertEqual(report["metrics"]["recallAtK"], 1)
        self.assertEqual(calls, [([revised], "Which section?")])

    def test_failure_report_does_not_expose_provider_details(self):
        async def retrieve(*_args):
            raise RuntimeError("secret-key-in-private-provider-url")

        dataset = {
            "id": "test",
            "documents": [],
            "cases": [{"id": "failure", "query": "Question", "expected": []}],
        }
        report = asyncio.run(EVAL["evaluate"](dataset, retrieve))
        self.assertFalse(report["passed"])
        self.assertNotIn("secret-key", json.dumps(report))
        self.assertEqual(report["cases"][0]["error"]["type"], "RuntimeError")

    def test_dataset_gold_is_valid_and_help_needs_no_ai_installation(self):
        dataset = EVAL["load_dataset"](EVAL["DATASET"])
        self.assertGreaterEqual(len(dataset["cases"]), 12)
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, "-I", "-S", "-B", str(SCRIPT), "--help"],
                cwd=directory,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=15,
                check=False,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--mode", result.stdout)
        self.assertIn("--retrieval-mode", result.stdout)


if __name__ == "__main__":
    unittest.main()
