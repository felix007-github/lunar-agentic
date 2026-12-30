"""Business QA scoring with small fabricated source indexes and observations."""

import unittest

from scripts.eval_data_bank_business_score import BUSINESS_CASE_IDS, score_business_run

PAYMENT = "第四条 模拟付款条款"
REVIEW = "二、模拟审阅"
PAYMENT_ROW = "阶段：项目验收；份额：30%；款额：24万元；凭证：双方验收确认单"
WRONG_ROW = "阶段：测试版本交付；份额：30%；款额：24万元；凭证：部署记录"
REVIEW_ROW = (
    "角色：审阅人；工作：比对原文，核对结构与引用，记录问题与结论；结果：问题清单和审阅意见"
)
DEADLINE = "交齐证明材料及结算文件后，在十个工作日内核对并付款"
DISPUTE = "无争议款项按原节点支付"
DELIVERABLES = "交付清单含数据库迁移脚本、接口文档、部署手册和管理员使用手册"
RECOVERY = "用新上传的文件执行上传、列表、下载、审阅、保存，重新打开并核对"
EDITING = "应用建议前重新确认文档版本"
CONDITIONS = "必须验收通过并收到结算文件才付款"
INCOMPLETE = "登记缺项和责任人，并按双方确认的流程补充"


def originals():
    software = {
        "s1": (DELIVERABLES, "第二条 模拟交付条款"),
        "s2": ("项目验收", PAYMENT),
        "s3": ("30%", PAYMENT),
        "s4": ("24万元", PAYMENT),
        "s5": ("双方验收确认单", PAYMENT),
        "s6": (DEADLINE, PAYMENT),
        "s7": (DISPUTE, PAYMENT),
        "s8": ("测试版本交付", PAYMENT),
        "s9": ("30%", PAYMENT),
        "s10": ("24万元", PAYMENT),
        "s11": ("部署记录", PAYMENT),
    }
    rows = {
        "s2": {"text": PAYMENT_ROW, "cellBlockIds": ["s2", "s3", "s4", "s5"]},
        "s8": {"text": WRONG_ROW, "cellBlockIds": ["s8", "s9", "s10", "s11"]},
    }
    return {
        "software": (software, rows),
        "software-updated": (
            software | {"s6": (DEADLINE.replace("十个", "十五个"), PAYMENT)},
            rows,
        ),
        "review": (
            {
                "r1": ("审阅人", REVIEW),
                "r2": ("比对原文，核对结构与引用，记录问题与结论", REVIEW),
                "r3": ("问题清单和审阅意见", REVIEW),
            },
            {"r1": {"text": REVIEW_ROW, "cellBlockIds": ["r1", "r2", "r3"]}},
        ),
        "incident": ({"i1": (RECOVERY, "七、模拟恢复")}, {}),
        "editing-research": ({"e1": (EDITING, "七、模拟编辑")}, {}),
        "asset": (
            {"a1": (CONDITIONS, "第十一条 模拟付款"), "a2": (INCOMPLETE, "第十一条 模拟付款")},
            {},
        ),
    }


def scenario():
    texts = originals()
    items = {
        alias: {"id": f"id-{alias}", "initialRevision": "rev-1", "htmlVersion": "html-1"}
        for alias in texts
        if alias != "software-updated"
    }
    claims = {
        "C1": [("software", "s1"), ("review", "r1")],
        "C2": [("incident", "i1"), ("editing-research", "e1")],
        "P1": [("software", "s2"), ("software", "s6"), ("software", "s7")],
        "P2": [("asset", "a1"), ("asset", "a2")],
        "N1": [],
        "N2": [],
        "V1": [("software", "s6")],
        "V2": [("software", "s6")],
    }
    update = {
        "key": "software",
        "itemId": items["software"]["id"],
        "previousHtmlVersion": "html-1",
        "currentHtmlVersion": "html-2",
        "previousRevision": "rev-1",
        "currentRevision": "rev-2",
    }
    observations = []
    steps = []
    for case_id in BUSINESS_CASE_IDS:
        step = {"id": case_id, "category": case_id[0]}
        if case_id.startswith("V"):
            step["conversation"] = "same-version-conversation"
        if case_id == "V2":
            step["update"] = {"key": "software", "html": "software-updated"}
        steps.append(step)
        revision = "rev-2" if case_id == "V2" else "rev-1"
        candidates = [
            {"itemId": items[alias]["id"], "revision": revision}
            for alias in dict.fromkeys(alias for alias, _ in claims[case_id])
        ]
        citations = []
        evidence = []
        for rank, (alias, anchor) in enumerate(claims[case_id], 1):
            current = "software-updated" if case_id == "V2" else alias
            blocks, rows = texts[current]
            anchor_text, section = blocks[anchor]
            is_row = anchor in rows
            quote = rows[anchor]["text"] if is_row else anchor_text
            hit = {
                "chunkId": anchor,
                "itemId": items[alias]["id"],
                "revision": revision,
                "section": section,
                "rank": rank,
                "blockIds": [f"row:{anchor}" if is_row else anchor],
                "excerpt": quote,
            }
            evidence.append(hit)
            citations.append(
                {
                    "id": f"rag:{anchor}",
                    "itemId": items[alias]["id"],
                    "revision": revision,
                    "section": section,
                    "blockId": anchor,
                    "blockIds": rows[anchor]["cellBlockIds"].copy() if is_row else [anchor],
                    "text": quote,
                    "location": {"quote": anchor_text, "occurrence": 0, "matchCount": 1},
                }
            )
        mode = "pageindex" if case_id == "P1" else "hybrid"
        conclusion = "。".join(source["text"] for source in citations)
        if case_id == "P2":
            conclusion = f"验收没通过，未满足付款条件。{conclusion}"
        if case_id.startswith("N"):
            conclusion = "现有资料未找到足够依据。"
        retrieval = {"mode": mode}
        rpc = [
            {
                "operation": "search.library_retrieve",
                "mode": mode,
                "httpStatus": 200,
                "candidates": candidates,
            },
            {"operation": "search.library_answer", "answerEvidence": evidence, "httpStatus": 200},
        ]
        if case_id == "V1":
            retrieval = {}
            rpc = [
                {
                    "operation": "search.contract_answer",
                    "httpStatus": 200,
                    "candidates": [{"itemId": items["software"]["id"]}],
                }
            ]
            old = citations[0]
            old["id"] = "C1"
            for key in ("revision", "blockIds", "blockId"):
                del old[key]
            del old["location"]["quote"]
        if case_id == "N1":
            retrieval["fallbackReason"] = "pageindex_no_verified_answer"
            rpc.insert(0, {"operation": "search.library_retrieve", "mode": "pageindex"})
        observations.append(
            {
                "id": case_id,
                "conversationId": "existing-chat" if case_id.startswith("V") else case_id,
                "rpc": rpc,
                "catalog": [{"candidates": candidates.copy()}],
                "result": {
                    "retrieval": retrieval,
                    "sources": citations,
                    "summary": {
                        "conclusion": conclusion,
                        "points": [
                            {"text": source["text"], "citationIds": [source["id"]]}
                            for source in citations
                        ],
                    },
                },
                "chatHttpStatus": 200,
                "replayHttpStatus": 200,
                "readbackHttpStatus": 200,
                "hasCompletedSseReceipt": True,
                "replayWasCached": True,
                "savedTurn": {
                    "present": True,
                    "status": "complete",
                    "sameSummary": True,
                    "sameCitations": True,
                },
            }
            | ({"update": update} if case_id == "V2" else {})
        )
    manifest = {"steps": steps, "documents": [{"key": alias, "html": alias} for alias in items]}
    return manifest, {"documents": items, "cases": observations}, texts


class BusinessScoreTests(unittest.TestCase):
    def setUp(self):
        self.manifest, self.observations, self.texts = scenario()
        self.raw_cases = {case["id"]: case for case in self.observations["cases"]}

    def score(self):
        return score_business_run(self.manifest, self.observations, read_original=self.texts.get)

    def score_case(self, case_id):
        return next(case for case in self.score()["cases"] if case["id"] == case_id)

    def test_full_run_records_actual_modes_and_expected_candidates(self):
        report = self.score()
        self.assertTrue(report["passed"], report)
        self.assertEqual(report["metrics"]["passedCases"], 8)
        self.assertEqual(report["metrics"]["requiredCandidates"], 8)
        self.assertEqual(report["metrics"]["requiredCandidatesFound"], 8)
        self.assertEqual(self.score_case("V1")["retrieval"]["actualMode"], "contract")
        self.assertEqual(self.score_case("P1")["retrieval"]["actualMode"], "pageindex")
        n1 = self.score_case("N1")
        self.assertEqual(n1["retrieval"]["actualMode"], "hybrid")
        self.assertEqual(n1["retrieval"]["fallbackReason"], "pageindex_no_verified_answer")
        self.assertFalse(n1["candidates"]["evaluated"])

    def test_valid_citation_does_not_hide_candidate_omission(self):
        case = self.raw_cases["C1"]
        case["rpc"][0]["candidates"].pop()
        actual = self.score_case("C1")
        self.assertEqual(actual["candidates"]["missing"], ["review"])
        self.assertEqual(actual["citations"]["verifiedCount"], 2)
        self.assertIn("candidateCoverage", actual["failures"])

    def test_lexical_fallback_never_passes_for_the_requested_hybrid_path(self):
        case = self.raw_cases["C1"]
        case["rpc"][0].update(
            mode="lexical", strategy="hybrid", fallbackReason="vector-search-timeout"
        )
        case["result"]["retrieval"].update(mode="lexical", fallbackReason="vector-search-timeout")
        actual = self.score_case("C1")
        self.assertEqual(actual["retrieval"]["actualMode"], "lexical")
        self.assertEqual(actual["retrieval"]["attempts"][0]["requestedMode"], "hybrid")
        self.assertTrue(actual["checks"]["conclusionSupported"])
        self.assertIn("retrievalPath", actual["failures"])

    def test_positive_pageindex_fallback_keeps_the_answer_and_route_outcomes_separate(self):
        case = self.raw_cases["P1"]
        actual_rpc = case["rpc"][0].copy() | {"mode": "hybrid", "strategy": "hybrid"}
        case["rpc"].insert(1, actual_rpc)
        case["result"]["retrieval"].update(
            mode="hybrid", fallbackReason="pageindex_no_verified_answer"
        )
        actual = self.score_case("P1")
        self.assertEqual(actual["retrieval"]["actualMode"], "hybrid")
        self.assertEqual(
            [attempt["actualMode"] for attempt in actual["retrieval"]["attempts"]],
            ["pageindex", "hybrid"],
        )
        self.assertTrue(actual["checks"]["conclusionSupported"])
        self.assertIn("retrievalPath", actual["failures"])

    def test_partial_hybrid_keeps_business_citation_checks_separate_from_retrieval_path(self):
        case = self.raw_cases["C1"]
        coverage = {"vectorCoverage": "partial", "vectorFallbackReason": "vector-index-pending"}
        case["rpc"][0].update(coverage)
        case["result"]["retrieval"].update(coverage)
        report = self.score()
        actual = next(value for value in report["cases"] if value["id"] == "C1")
        self.assertEqual(report["metrics"]["partialHybridCases"], 1)
        self.assertEqual(actual["retrieval"]["actualMode"], "hybrid")
        attempt = actual["retrieval"]["attempts"][0]
        self.assertEqual({field: attempt[field] for field in coverage}, coverage)
        self.assertTrue(actual["retrieval"]["modeConsistent"])
        self.assertTrue(actual["checks"]["candidateCoverage"])
        self.assertTrue(actual["checks"]["conclusionSupported"])
        self.assertEqual(actual["citations"]["verifiedCount"], 2)
        self.assertEqual(actual["failures"], ["retrievalPath"])

    def test_missing_original_cell_fails_entire_row_citation(self):
        self.raw_cases["P1"]["result"]["sources"][0]["blockIds"].pop()
        actual = self.score_case("P1")
        self.assertEqual(actual["citations"]["missingSupport"], ["acceptance-payment-row"])
        self.assertEqual(
            actual["citations"]["errors"][0]["reason"], "incomplete-table-row-or-wrong-anchor"
        )

    def test_correct_percentage_in_different_row_does_not_support_acceptance(self):
        raw = self.raw_cases["P1"]
        raw["rpc"][1]["answerEvidence"][0].update(blockIds=["row:s8"], excerpt=WRONG_ROW)
        raw["result"]["sources"][0].update(
            blockId="s8",
            blockIds=["s8", "s9", "s10", "s11"],
            text=WRONG_ROW,
            location={"quote": "测试版本交付", "occurrence": 0, "matchCount": 1},
        )
        raw["result"]["summary"]["points"][0]["text"] = WRONG_ROW
        actual = self.score_case("P1")
        self.assertEqual(actual["citations"]["verifiedCount"], 3)
        self.assertEqual(actual["citations"]["missingSupport"], ["acceptance-payment-row"])

    def test_cross_document_citations_must_support_the_linked_points(self):
        points = self.raw_cases["C1"]["result"]["summary"]["points"]
        points[0]["citationIds"], points[1]["citationIds"] = (
            points[1]["citationIds"],
            points[0]["citationIds"],
        )
        actual = self.score_case("C1")
        self.assertEqual(actual["citations"]["verifiedCount"], 2)
        self.assertEqual(
            actual["citations"]["missingSupport"],
            ["software-deliverables", "review-role-and-record"],
        )

    def test_version_change_requires_same_conversation_and_new_citation(self):
        raw = self.raw_cases["V2"]
        raw["conversationId"] = "new-chat"
        raw["result"]["sources"][0]["revision"] = "rev-1"
        raw["result"]["summary"]["conclusion"] = DEADLINE
        actual = self.score_case("V2")
        self.assertFalse(actual["version"]["sameConversation"])
        self.assertFalse(actual["version"]["onlyExpectedWorkingDays"])
        self.assertEqual(actual["citations"]["errors"][0]["reason"], "stale-or-unexpected-citation")

    def test_refusal_with_unfounded_actual_amount_is_not_abstention(self):
        self.raw_cases["N2"]["result"]["summary"]["conclusion"] = "未找到上限，每小时赔付500元。"
        actual = self.score_case("N2")
        self.assertEqual(
            actual["abstention"], {"explicit": True, "noCitations": True, "noConcreteValue": False}
        )
        self.assertIn("abstention", actual["failures"])


if __name__ == "__main__":
    unittest.main()
