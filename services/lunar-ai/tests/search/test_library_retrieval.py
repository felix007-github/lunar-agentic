import asyncio
import copy
import json
from threading import Event
from types import SimpleNamespace

import pytest

from lunar_ai.common.retrieval import reciprocal_rank_fusion
from lunar_ai.common.search.recovery import recovery_evidence_groups
from lunar_ai.errors import AIServiceError
from lunar_ai.services.search import library_retrieval, library_vectors
from lunar_ai.services.search.library_answers import answer_library_question
from lunar_ai.services.search.library_retrieval import DataBankRetrieval


def document(identity="policy", text="Employees may take fifteen days of annual vacation."):
    return {
        "itemId": identity,
        "title": "Employee handbook",
        "revision": "version-1",
        "documentType": "business",
        "blocks": [{"id": "b000001", "text": text, "section": "Leave"}],
    }


class Embeddings:
    def __init__(self):
        self.batches = []

    async def embed(self, texts):
        self.batches.append(texts)
        return [[float("vacation" in text or "休假" in text), 1.0] for text in texts]


class Vectors:
    def __init__(self):
        self.stages, self.lookups, self.searches, self.entries = [], [], [], {}
        self.fail_stage = self.fail_search = False

    async def reuse(self, storage_id, chunk_count):
        self.lookups.append(storage_id)
        return len(self.entries.get(storage_id, ())) == chunk_count

    async def stage(self, storage_id, request, values):
        self.stages.append(storage_id)
        if self.fail_stage:
            raise AIServiceError(502, "fixture-stage-failed", "Stage failed")
        self.entries[storage_id] = request.chunks

    async def search(self, storage_ids, value, limit):
        self.searches.append(tuple(storage_ids))
        if self.fail_search:
            raise AIServiceError(502, "fixture-search-failed", "Search failed")
        return [
            "unknown-provider-id",
            *(
                chunk.chunk_id
                for storage_id in storage_ids
                for chunk in self.entries.get(storage_id, ())
            ),
        ][:limit]

    async def prune_expired(self):
        pass


def test_long_blocks_keep_exact_offsets_and_revision_locations():
    async def scenario():
        original = document(text="休假政策：" + "每位员工按制度申请年假。" * 400)
        result = await DataBankRetrieval().retrieve("shared", [original], "年假", limit=50)
        assert result["mode"] == "lexical"
        assert result["chunkCount"] > 1
        assert result["hits"]
        for hit in result["hits"]:
            assert hit["blockIds"] == ["b000001"]
            assert hit["revision"] == original["revision"]
            assert (
                hit["text"] == original["blocks"][0]["text"][hit["startOffset"] : hit["endOffset"]]
            )

    asyncio.run(scenario())


def test_hybrid_retrieval_keeps_grouped_table_evidence_in_one_chunk():
    async def scenario():
        review = document(
            "review",
            "角色：审阅人；主要职责：核对结构与引用，记录问题；交付记录：问题清单与审阅意见。",
        )
        review["blocks"][0].update(id="row:b000001", section="角色与职责分工")
        software = document("software", "项目交付应附数据库变更脚本、接口说明及部署手册。")
        engine = DataBankRetrieval(Embeddings(), Vectors())
        try:
            arguments = (
                "shared",
                [review, software],
                "交付需要哪些技术资料？入库审阅由谁核对结构和引用？",
            )
            await engine.retrieve(*arguments)
            await asyncio.wait_for(engine.wait_for_indexing(), 2)
            result = await engine.retrieve(*arguments)
            assert result["mode"] == "hybrid"
            (row,) = [hit for hit in result["hits"] if hit.get("tableRow")]
            assert row["text"] == review["blocks"][0]["text"]
            assert row["blockIds"] == ["row:b000001"]
            assert (row["startOffset"], row["endOffset"]) == (0, len(row["text"]))
            assert any(hit["itemId"] == "software" for hit in result["hits"])
        finally:
            await engine.aclose()

    asyncio.run(scenario())


def test_background_revision_index_reuses_documents_across_candidate_sets():
    async def scenario():
        embeddings, vectors = Embeddings(), Vectors()
        engine = DataBankRetrieval(embeddings, vectors, "test-embedding-namespace")
        first, second = document("alpha"), document("beta", "Vacation must be approved in writing.")
        try:
            cold = await engine.retrieve("both", [first, second], "vacation", library_scope="bank")
            assert cold["mode"] == "lexical"
            await asyncio.wait_for(engine.wait_for_indexing(), 2)
            assert len(vectors.stages) == 2
            assert len(embeddings.batches) == 2  # One batch for each individual document.

            warm = await engine.retrieve("both", [first, second], "vacation", library_scope="bank")
            assert warm["mode"] == "hybrid"
            old_ids = set(vectors.searches[-1])
            assert old_ids == set(vectors.stages)
            assert embeddings.batches[-1] == ["vacation"]
            assert len(embeddings.batches) == 3

            subset = await engine.retrieve("just-beta", [second], "vacation", library_scope="bank")
            assert subset["mode"] == "hybrid"
            assert {hit["itemId"] for hit in subset["hits"]} == {"beta"}
            assert set(vectors.searches[-1]) < old_ids
            (beta_id,) = vectors.searches[-1]
            assert len(vectors.stages) == 2

            edited = document("alpha", "Annual vacation is now twenty days.")
            edited["revision"] = "version-2"
            pending = await engine.retrieve(
                "both", [edited, second], "vacation", library_scope="bank"
            )
            assert pending["mode"] == "hybrid"
            assert pending["vectorCoverage"] == "partial"
            assert pending["vectorFallbackReason"] == "vector-index-pending"
            assert "fallbackReason" not in pending
            assert vectors.searches[-1] == (beta_id,)
            assert {hit["revision"] for hit in pending["hits"] if hit["itemId"] == "alpha"} == {
                "version-2"
            }
            await asyncio.wait_for(engine.wait_for_indexing(), 2)
            assert len(vectors.stages) == 3
            assert embeddings.batches[-1][0].endswith(edited["blocks"][0]["text"])
            updated = await engine.retrieve(
                "both", [edited, second], "vacation", library_scope="bank"
            )
            assert updated["mode"] == "hybrid"
            assert "vectorCoverage" not in updated
            assert updated["indexId"] != warm["indexId"]
            assert set(vectors.searches[-1]) == {beta_id, vectors.stages[-1]}
            assert {hit["revision"] for hit in updated["hits"] if hit["itemId"] == "alpha"} == {
                "version-2"
            }
            assert vectors.stages[0] in vectors.entries  # Old vectors may live until TTL cleanup.

            isolated = await engine.retrieve(
                "just-beta", [second], "vacation", library_scope="different-bank"
            )
            assert isolated["mode"] == "lexical"
            await asyncio.wait_for(engine.wait_for_indexing(), 2)
            other = await engine.retrieve(
                "just-beta", [second], "vacation", library_scope="different-bank"
            )
            assert other["mode"] == "hybrid"
            assert vectors.searches[-1] == (vectors.stages[-1],)
            assert vectors.stages[-1] not in old_ids
        finally:
            await engine.aclose()

    asyncio.run(scenario())


def test_partial_index_retains_competing_lexical_evidence_and_reports_dense_failures():
    async def scenario():
        release = asyncio.Event()

        class GatedVectors(Vectors):
            hold_new = False

            async def stage(self, storage_id, request, values):
                if self.hold_new:
                    await release.wait()
                await super().stage(storage_id, request, values)

        vectors = GatedVectors()
        engine = DataBankRetrieval(Embeddings(), vectors)
        old = document("old", "Employees may take fifteen days of annual vacation.")
        old["blocks"].append(
            {"id": "carryover", "section": "Leave", "text": "Vacations have a carryover limit."}
        )
        new = document("new", "Vacation payout requires manager approval.")
        query = "vacation payout"
        documents = [old, new]
        try:
            await engine.retrieve("shared", [old], query)
            await asyncio.wait_for(engine.wait_for_indexing(), 2)
            (ready_id,) = vectors.stages
            vectors.hold_new = True

            lexical = await DataBankRetrieval().retrieve("shared", documents, query, limit=2)
            assert lexical["hits"][0]["itemId"] == "new"
            mixed = await asyncio.wait_for(engine.retrieve("shared", documents, query, limit=2), 2)
            assert mixed["mode"] == "hybrid"
            assert mixed["vectorCoverage"] == "partial"
            assert mixed["vectorFallbackReason"] == "vector-index-pending"
            assert "fallbackReason" not in mixed
            assert vectors.searches == [(ready_id,)]
            assert [hit["itemId"] for hit in mixed["hits"]] == ["old", "new"]
            old_hit, new_hit = mixed["hits"]
            assert "denseRank" in old_hit
            assert "denseRank" not in new_hit
            assert new_hit["lexicalRank"] == 1
            assert new_hit["revision"] == new["revision"]
            assert new_hit["text"] == new["blocks"][0]["text"]

            unrelated = await engine.retrieve("shared", documents, "carryover", limit=2)
            assert {hit["itemId"] for hit in unrelated["hits"]} == {"old"}

            vectors.fail_search = True
            fallback = await engine.retrieve("shared", documents, query, limit=2)
            assert fallback["mode"] == "lexical"
            assert fallback["fallbackReason"] == "vector-search-failed"
            assert "vectorCoverage" not in fallback
            assert fallback["hits"] == lexical["hits"]
        finally:
            release.set()
            await engine.aclose()

    asyncio.run(scenario())


def test_literal_recovery_replaces_a_generic_hit_before_the_pending_witness():
    sources = [
        ("leading", "old", "Employees may take fifteen days of annual vacation."),
        ("generic", "old", "Vacations have a carryover limit."),
        ("pending", "new", "Vacation payout requires manager approval."),
        ("literal", "old", "Annual vacation requires a written record."),
    ]
    ranked = [{"chunkId": identifier} for identifier, _, _ in sources]
    metadata = {
        identifier: {
            "itemId": item,
            "revision": "version-1",
            "text": text,
            "section": "Leave",
            "blockIds": [identifier],
        }
        for identifier, item, text in sources
    }
    hits = library_retrieval._retain_lexical_evidence(
        ranked,
        ["pending", "literal", "leading"],
        metadata,
        limit=3,
        terms=["written record"],
        pending_witness="pending",
    )
    assert [hit["chunkId"] for hit in hits] == ["leading", "literal", "pending"]


@pytest.mark.parametrize("mode", ["lexical", "hybrid"])
def test_payment_section_recovers_an_operative_clause_within_the_same_top_twelve(mode):
    async def scenario():
        engine = (
            DataBankRetrieval(Embeddings(), Vectors()) if mode == "hybrid" else DataBankRetrieval()
        )
        section = "第四条 付款方式"
        quote = "甲方应于收到合格发票之日起五个工作日内汇至指定账户。"
        contract = {
            "itemId": "service-agreement",
            "title": "技术服务协议",
            "revision": "version-1",
            "documentType": "contract",
            "blocks": [
                {
                    "id": f"acceptance-{index}",
                    "text": f"交付后由专员验收交付成果并签署验收单。批次 {index}。",
                    "section": "第三条 交付验收",
                }
                for index in range(16)
            ]
            + [
                {"id": "payment-heading", "text": section, "section": section},
                {"id": "payment-rate", "text": "30%", "section": section},
                {"id": "payment-clause", "text": quote, "section": section},
            ],
        }
        policy = {
            **document("warehouse-policy"),
            "blocks": [
                {
                    "id": "not-contract-evidence",
                    "text": "甲方应于收到合格收据之日起三个工作日内汇至指定账户。",
                    "section": section,
                }
            ],
        }
        query = "交活后怎么打钱\n付款\n支付\n交付\n验收"
        scope = "authorized"
        corpus = [contract, policy]
        try:
            if mode == "hybrid":
                await engine.retrieve(scope, corpus, query, limit=12)
                await asyncio.wait_for(engine.wait_for_indexing(), 2)
            baseline = await engine.retrieve(scope, corpus, query, limit=12)
            recovered = await engine.retrieve(
                scope, corpus, query, limit=12, payment_section_recovery=True
            )
        finally:
            await engine.aclose()
        base_hits, hits = baseline["hits"], recovered["hits"]
        assert baseline["mode"] == recovered["mode"] == mode
        assert len(base_hits) == len(hits) == 12
        assert not any(hit["blockIds"] == ["payment-clause"] for hit in base_hits)
        assert base_hits[0] == hits[0]
        assert [hit["rank"] for hit in hits] == list(range(1, 13))
        base_ids = {hit["chunkId"] for hit in base_hits}
        hit_ids = {hit["chunkId"] for hit in hits}
        assert len(hit_ids) == 12 and 1 <= len(hit_ids - base_ids) <= 3
        assert all(hit["itemId"] != policy["itemId"] for hit in hits)
        assert all(hit["blockIds"] != ["payment-rate"] for hit in hits)
        (payment,) = [hit for hit in hits if hit["blockIds"] == ["payment-clause"]]
        assert payment["itemId"] == contract["itemId"]
        assert payment["revision"] == contract["revision"]
        assert payment["text"] == quote[payment["startOffset"] : payment["endOffset"]] == quote

    asyncio.run(scenario())


def test_focused_english_evidence_survives_hybrid_fusion_with_the_same_top_twelve():
    async def scenario():
        class AdministrativeVectors(Vectors):
            async def search(self, storage_ids, value, limit):
                # Force dense ranks to prefer docket chatter that also matches "court".
                return [
                    chunk.chunk_id
                    for storage_id in storage_ids
                    for chunk in self.entries[storage_id]
                    if chunk.text.startswith("Court administrative circular")
                ][:limit]

        section = "Evidence and burden of proof"
        evidence = {
            "proof": "The court held that the claimant had not met the burden of proof.",
            "evidence": "The court credited the contemporaneous witness statement as EVIDENCE.",
        }
        report = {
            **document("legal-report"),
            "title": "Procedural decision report",
            "documentType": "report",
            "blocks": [
                {
                    "id": f"docket-{index}",
                    "text": f"Court administrative circular {index} confirms the hearing calendar.",
                    "section": "Calendar",
                }
                for index in range(16)
            ]
            + [
                {"id": block_id, "text": text, "section": section}
                for block_id, text in evidence.items()
            ]
            + [
                {"id": "heading", "text": section, "section": section},
                {
                    "id": "substring",
                    "text": "Procedural metadata evidences separate burdens of proof.",
                    "section": "Procedural notes",
                },
            ],
        }
        query = "请逐条引用英文报告中的证据原文。\ncourt\nevidence\nburden of proof"
        engine = DataBankRetrieval(Embeddings(), AdministrativeVectors())
        try:
            lexical = await engine.retrieve("authorized", [report], query, limit=12)
            await asyncio.wait_for(engine.wait_for_indexing(), 2)
            baseline = await engine.retrieve("authorized", [report], query, limit=12)
            focused = await engine.retrieve(
                "authorized",
                [report],
                query,
                limit=12,
                lexical_evidence_terms=("evidence", "burden of proof"),
            )
        finally:
            await engine.aclose()

        assert lexical["mode"] == "lexical"
        assert focused["mode"] == baseline["mode"] == "hybrid"
        assert focused["indexId"] == baseline["indexId"]
        lexical_hits = {hit["blockIds"][0]: hit for hit in lexical["hits"]}
        assert {"proof", "evidence", "heading", "substring"} <= lexical_hits.keys()
        baseline_ids = {hit["chunkId"] for hit in baseline["hits"]}
        focused_ids = {hit["chunkId"] for hit in focused["hits"]}
        assert len(focused_ids) == len(baseline_ids) == 12
        exact_ids = {lexical_hits[block_id]["chunkId"] for block_id in evidence}
        assert not (exact_ids & baseline_ids)
        assert focused_ids - baseline_ids == exact_ids
        assert focused["hits"][: -len(exact_ids)] == baseline["hits"][: -len(exact_ids)]
        assert [hit["rank"] for hit in focused["hits"]] == list(range(1, 13))
        for hit in focused["hits"]:
            block_id = hit["blockIds"][0]
            if block_id in evidence:
                assert hit["itemId"] == report["itemId"]
                assert hit["revision"] == report["revision"]
                original = evidence[block_id]
                assert hit["text"] == original[hit["startOffset"] : hit["endOffset"]] == original

    asyncio.run(scenario())


def test_recovery_synonyms_only_expand_relevant_objectives():
    (rto,) = recovery_evidence_groups("业务重启目标是多少？")
    (rpo,) = recovery_evidence_groups("数据副本容忍丢失多长时间？")
    (chinese_only,) = recovery_evidence_groups("业务重启目标是多少？只查中文。")
    assert "recovery time objective" in rto
    assert "recovery point objective" in rpo
    assert "恢复点目标" in recovery_evidence_groups("What is the RPO?")[0]
    assert chinese_only and all(not term.isascii() for term in chinese_only)
    assert not recovery_evidence_groups("账户权限什么时候恢复？")


@pytest.mark.parametrize("mode", ["lexical", "hybrid"])
@pytest.mark.parametrize("shared_block", [False, True], ids=["separate-objectives", "shared-block"])
def test_recovery_evidence_leads_native_ranking_without_displacing_comparison(mode, shared_block):
    async def scenario():
        engine = (
            DataBankRetrieval(Embeddings(), Vectors()) if mode == "hybrid" else DataBankRetrieval()
        )
        notice = document("notice", "确认高危安全事件后，应在二十四小时内上报事件并通知负责人。")
        agreement = {
            **document("continuity"),
            "title": "Continuity agreement",
            "blocks": [
                {
                    "id": "restore",
                    "text": "The recovery time objective is two hours after a critical outage.",
                    "section": "Disaster recovery",
                },
                {
                    "id": "data-loss",
                    "text": "The recovery point objective is twenty-four hours for client records.",
                    "section": "Disaster recovery",
                },
            ],
        }
        if shared_block:
            agreement["blocks"] = [
                {
                    "id": "recovery",
                    "text": " ".join(block["text"] for block in agreement["blocks"]),
                    "section": "Disaster recovery",
                }
            ]
        distractors = [
            document(f"memo-{i}", "供应商云服务的业务重启方案和数据副本配置要求见内部备忘录。")
            for i in range(16)
        ]
        heading = {
            **document("heading"),
            "blocks": [
                {
                    "id": "rto-heading",
                    "text": "Recovery time objective",
                    "section": "Recovery time objective",
                }
            ],
        }
        corpus = [*distractors, notice, agreement, heading]
        question = "供应商云服务的业务重启目标和数据副本容忍丢失时间分别是多少？"
        comparison = "对比高危安全事件上报时限和云服务供应商承诺的灾难恢复时限。"
        try:
            if mode == "hybrid":
                await engine.retrieve("authorized", corpus, question, limit=8)
                await asyncio.wait_for(engine.wait_for_indexing(), 2)
            recovered = await engine.retrieve("authorized", corpus, question, limit=8)
            compared = await engine.retrieve("authorized", corpus, comparison, limit=8)
            tight_comparison = await engine.retrieve("authorized", corpus, comparison, limit=2)
        finally:
            await engine.aclose()
        assert recovered["mode"] == compared["mode"] == tight_comparison["mode"] == mode
        assert len(recovered["hits"]) == len(compared["hits"]) == 8
        assert len(tight_comparison["hits"]) == 2
        expected = {block["id"]: block["text"] for block in agreement["blocks"]}
        leading = recovered["hits"][: len(expected)]
        assert {hit["blockIds"][0]: hit["text"] for hit in leading} == expected
        assert [hit["rank"] for hit in leading] == list(range(1, len(expected) + 1))
        for result in (compared, tight_comparison):
            assert {hit["itemId"] for hit in result["hits"][:2]} == {"notice", "continuity"}

    asyncio.run(scenario())


def test_comparison_preserves_evidence_from_both_queried_policies():
    async def scenario():
        engine = DataBankRetrieval(Embeddings(), Vectors())
        corpus = [
            document(
                f"registration-{index}",
                f"Registration approvals are mandatory. Request {index} requires review.",
            )
            for index in range(16)
        ] + [document("leaving", "Departure notification must be submitted within four days.")]
        question = "Compare registration approvals with departure notification."
        try:
            await engine.retrieve("comparison", corpus, question, limit=2)
            await asyncio.wait_for(engine.wait_for_indexing(), 2)
            result = await engine.retrieve("comparison", corpus, question, limit=2)
        finally:
            await engine.aclose()
        assert result["mode"] == "hybrid"
        assert len(result["hits"]) == 2
        assert {hit["itemId"].partition("-")[0] for hit in result["hits"]} == {
            "registration",
            "leaving",
        }

    asyncio.run(scenario())


def test_pending_index_does_not_block_lexical_search_or_embed_the_question():
    async def scenario():
        started, release = asyncio.Event(), asyncio.Event()

        class BlockingStage(Vectors):
            async def stage(self, storage_id, request, values):
                started.set()
                await release.wait()
                await super().stage(storage_id, request, values)

        embeddings, vectors = Embeddings(), BlockingStage()
        engine = DataBankRetrieval(embeddings, vectors)
        docs = [document()]
        try:
            first = await asyncio.wait_for(engine.retrieve("first", docs, "vacation"), 2)
            await asyncio.wait_for(started.wait(), 2)
            pending = await asyncio.wait_for(engine.retrieve("first", docs, "Annual vacation"), 2)
            assert first["mode"] == pending["mode"] == "lexical"
            assert pending["hits"][0]["itemId"] == "policy"
            assert pending["hits"][0]["text"] == docs[0]["blocks"][0]["text"]
            assert not vectors.searches
            assert len(embeddings.batches) == 1
            assert embeddings.batches[0][0].endswith(docs[0]["blocks"][0]["text"])

            release.set()
            await asyncio.wait_for(engine.wait_for_indexing(), 2)
            warm = await engine.retrieve("first", docs, "Annual vacation")
            assert warm["mode"] == "hybrid"
            assert "denseRank" in warm["hits"][0]
            assert embeddings.batches[-1] == ["Annual vacation"]
            assert vectors.stages == list(vectors.searches[-1])
        finally:
            release.set()
            await engine.aclose()

    asyncio.run(scenario())


def test_background_stage_failure_keeps_lexical_results_during_retry_backoff(monkeypatch):
    async def scenario():
        now = 1_000.0
        monkeypatch.setattr(library_vectors, "time", SimpleNamespace(monotonic=lambda: now))
        embeddings, vectors = Embeddings(), Vectors()
        vectors.fail_stage = True
        engine = DataBankRetrieval(embeddings, vectors)
        try:
            first = await engine.retrieve("shared", [document()], "vacation")
            assert first["mode"] == "lexical"
            await asyncio.wait_for(engine.wait_for_indexing(), 2)
            assert len(vectors.stages) == 2
            assert not vectors.entries

            vectors.fail_stage = False
            for _ in range(2):
                pending = await engine.retrieve("shared", [document()], "vacation")
                assert pending["mode"] == "lexical"
                assert pending["hits"] == first["hits"]
            await asyncio.wait_for(engine.wait_for_indexing(), 2)
            assert len(vectors.stages) == 2
            assert len(embeddings.batches) == 2
            assert not vectors.searches

            now += library_vectors._RETRY_SECONDS + 1
            retry = await engine.retrieve("shared", [document()], "vacation")
            assert retry["mode"] == "lexical"
            await asyncio.wait_for(engine.wait_for_indexing(), 2)
            recovered = await engine.retrieve("shared", [document()], "vacation")
            assert recovered["mode"] == "hybrid"
            assert len(vectors.stages) == 3
        finally:
            await engine.aclose()

    asyncio.run(scenario())


def test_transient_stage_failure_is_retried_in_the_background():
    class FlakyVectors(Vectors):
        async def stage(self, storage_id, request, values):
            self.fail_stage = not self.stages
            await super().stage(storage_id, request, values)

    async def scenario():
        vectors = FlakyVectors()
        engine = DataBankRetrieval(Embeddings(), vectors)
        try:
            assert (await engine.retrieve("shared", [document()], "vacation"))["mode"] == "lexical"
            await asyncio.wait_for(engine.wait_for_indexing(), 2)
            assert len(vectors.stages) == 2
            assert vectors.stages[0] == vectors.stages[1]
            assert (await engine.retrieve("shared", [document()], "vacation"))["mode"] == "hybrid"
        finally:
            await engine.aclose()

    asyncio.run(scenario())


def test_query_vector_failure_falls_back_to_exact_lexical_evidence():
    async def scenario():
        embeddings, vectors = Embeddings(), Vectors()
        engine = DataBankRetrieval(embeddings, vectors)
        try:
            expected = await engine.retrieve("shared", [document()], "vacation")
            await asyncio.wait_for(engine.wait_for_indexing(), 2)
            vectors.fail_search = True
            fallback = await engine.retrieve("shared", [document()], "vacation")
            assert fallback["mode"] == "lexical"
            assert fallback["fallbackReason"] == "vector-search-failed"
            assert fallback["hits"] == expected["hits"]
            vectors.fail_search = False
            recovered = await engine.retrieve("shared", [document()], "vacation")
            assert recovered["mode"] == "hybrid"
            assert len(vectors.stages) == 1
        finally:
            await engine.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("phase", ["embedding", "search"])
def test_warm_dense_query_timeout_returns_lexical_without_rebuilding(monkeypatch, phase):
    monkeypatch.setattr(library_retrieval, "VECTOR_SEARCH_TIMEOUT", 0.02)

    class SlowEmbeddings(Embeddings):
        async def embed(self, texts):
            if phase == "embedding" and texts == ["vacation"]:
                await asyncio.Event().wait()
            return await super().embed(texts)

    class SlowVectors(Vectors):
        async def search(self, storage_ids, value, limit):
            await asyncio.Event().wait()

    async def scenario():
        vectors = SlowVectors()
        engine = DataBankRetrieval(SlowEmbeddings(), vectors)
        try:
            cold = await engine.retrieve("shared", [document()], "vacation")
            await engine.wait_for_indexing()
            warmed = await asyncio.wait_for(engine.retrieve("shared", [document()], "vacation"), 1)
            assert cold["fallbackReason"] == "vector-index-pending"
            assert warmed["mode"] == "lexical"
            assert warmed["fallbackReason"] == f"vector-{phase}-timeout"
            assert warmed["hits"] == cold["hits"]
            assert len(vectors.stages) == 1
        finally:
            await engine.aclose()

    asyncio.run(scenario())


def test_missing_ready_points_fall_back_and_recheck_in_background():
    async def scenario():
        vectors = Vectors()
        engine = DataBankRetrieval(Embeddings(), vectors)
        try:
            cold = await engine.retrieve("shared", [document()], "vacation")
            await engine.wait_for_indexing()
            storage_id = vectors.stages[0]
            del vectors.entries[storage_id]

            missing = await engine.retrieve("shared", [document()], "vacation")
            assert missing["mode"] == "lexical"
            assert missing["fallbackReason"] == "vector-search-no-matches"
            assert missing["hits"] == cold["hits"]
            rebuilding = await engine.retrieve("shared", [document()], "vacation")
            assert rebuilding["mode"] == "lexical"
            assert rebuilding["fallbackReason"] == "vector-index-pending"
            assert rebuilding["hits"] == cold["hits"]
            await engine.wait_for_indexing()

            assert vectors.stages == [storage_id, storage_id]
            restored = await engine.retrieve("shared", [document()], "vacation")
            assert restored["mode"] == "hybrid"
        finally:
            await engine.aclose()

    asyncio.run(scenario())


def test_restarted_worker_reuses_published_vectors_and_rebuilds_missing_versions():
    async def scenario():
        vectors = Vectors()
        docs = [document("alpha"), document("beta")]

        async def warm():
            embeddings = Embeddings()
            engine = DataBankRetrieval(embeddings, vectors)
            try:
                cold = await engine.retrieve("shared", docs, "vacation")
                await asyncio.wait_for(engine.wait_for_indexing(), 2)
                assert cold["mode"] == "lexical"
                warmed = await engine.retrieve("shared", docs, "vacation")
                assert warmed["mode"] == "hybrid"
                assert embeddings.batches[-1] == ["vacation"]
                return len(embeddings.batches) - 1
            finally:
                await engine.aclose()

        assert await warm() == 2
        first_ids = set(vectors.stages)
        assert await warm() == 0
        assert len(vectors.stages) == 2
        assert set(vectors.lookups) == first_ids
        expired = vectors.stages[0]
        del vectors.entries[expired]
        assert await warm() == 1
        assert vectors.stages[2:] == [expired]

    asyncio.run(scenario())


def test_close_cancels_both_inflight_builds_and_does_not_stage_pending_documents():
    async def scenario():
        started = asyncio.Event()
        cancelled = set()

        class BlockingStage(Vectors):
            async def stage(self, storage_id, request, values):
                self.stages.append(storage_id)
                if len(self.stages) == 2:
                    started.set()
                try:
                    await asyncio.Future()
                except asyncio.CancelledError:
                    cancelled.add(storage_id)
                    raise

        vectors = BlockingStage()
        engine = DataBankRetrieval(Embeddings(), vectors)
        try:
            cold = await asyncio.wait_for(
                engine.retrieve(
                    "shared", [document("alpha"), document("beta"), document("gamma")], "vacation"
                ),
                2,
            )
            assert cold["mode"] == "lexical"
            await asyncio.wait_for(started.wait(), 2)
        finally:
            await asyncio.wait_for(engine.aclose(), 2)
        assert len(vectors.stages) == 2
        assert cancelled == set(vectors.stages)

    asyncio.run(scenario())


@pytest.mark.parametrize("outcome", ["success", "ranking_error", "cancel"])
def test_vector_lookup_overlaps_lexical_ranking_and_finishes_with_request(monkeypatch, outcome):
    async def scenario():
        loop = asyncio.get_running_loop()
        vector_started = Event()
        ranked, finished = asyncio.Event(), asyncio.Event()
        vectors = Vectors()
        engine = DataBankRetrieval(Embeddings(), vectors)
        search = vectors.search
        rank = library_retrieval.LexicalIndex.search

        async def lookup(*args):
            vector_started.set()
            try:
                await ranked.wait()
                return await search(*args)
            finally:
                finished.set()

        def lexical(*args):
            assert vector_started.wait(timeout=3)
            if outcome == "ranking_error":
                raise RuntimeError("ranking failed")
            if outcome == "cancel":
                loop.call_soon_threadsafe(job.cancel)
                return []
            result = rank(*args)
            loop.call_soon_threadsafe(ranked.set)
            return result

        async with asyncio.timeout(10):
            try:
                await engine.retrieve("shared", [document()], "vacation")
                await engine.wait_for_indexing()
                expected = await engine.retrieve("shared", [document()], "vacation")
                assert expected["mode"] == "hybrid"
                monkeypatch.setattr(vectors, "search", lookup)
                monkeypatch.setattr(library_retrieval.LexicalIndex, "search", lexical)
                job = asyncio.create_task(engine.retrieve("shared", [document()], "vacation"))
                if outcome == "ranking_error":
                    with pytest.raises(RuntimeError, match="ranking failed"):
                        await job
                elif outcome == "cancel":
                    with pytest.raises(asyncio.CancelledError):
                        await job
                else:
                    assert await job == expected
                assert finished.is_set()
            finally:
                await engine.aclose()

    asyncio.run(scenario())


def test_ready_snapshot_allows_concurrent_vector_searches():
    async def scenario():
        searching, concurrent, release = asyncio.Event(), asyncio.Event(), asyncio.Event()

        class BlockingSearch(Vectors):
            active = 0
            block = False

            async def search(self, storage_ids, value, limit):
                if self.block:
                    self.active += 1
                    searching.set()
                    if self.active == 2:
                        concurrent.set()
                    try:
                        await release.wait()
                    finally:
                        self.active -= 1
                return await super().search(storage_ids, value, limit)

        vectors = BlockingSearch()
        engine = DataBankRetrieval(Embeddings(), vectors)
        try:
            await engine.retrieve("shared", [document()], "vacation")
            await asyncio.wait_for(engine.wait_for_indexing(), 2)
            initial = await engine.retrieve("shared", [document()], "vacation")
            assert initial["mode"] == "hybrid"
            vectors.block = True
            jobs = [asyncio.create_task(engine.retrieve("shared", [document()], "vacation"))]
            try:
                await asyncio.wait_for(searching.wait(), 2)
                jobs.append(
                    asyncio.create_task(engine.retrieve("shared", [document()], "vacation"))
                )
                await asyncio.wait_for(concurrent.wait(), 2)
            finally:
                release.set()
                results = await asyncio.gather(*jobs)
            assert results == [initial, initial]
            assert len(vectors.stages) == 1
        finally:
            await engine.aclose()

    asyncio.run(scenario())


@pytest.mark.parametrize("mutation", ["duplicate-document", "duplicate-block", "unknown-field"])
def test_invalid_snapshot_is_rejected_before_embedding(mutation):
    async def scenario():
        embeddings, vectors = Embeddings(), Vectors()
        documents = [document()]
        if mutation == "duplicate-document":
            documents.append(copy.deepcopy(documents[0]))
        elif mutation == "duplicate-block":
            documents[0]["blocks"].append(copy.deepcopy(documents[0]["blocks"][0]))
        else:
            documents[0]["endpoint"] = "http://not-allowed.test"
        with pytest.raises(AIServiceError) as failure:
            await DataBankRetrieval(embeddings, vectors).retrieve("shared", documents, "vacation")
        assert failure.value.status == 422
        assert embeddings.batches == []

    asyncio.run(scenario())


def test_shared_rrf_deduplicates_and_rejects_unknown_provider_ids():
    result = reciprocal_rank_fusion(["b", "b", "alien"], ["a", "b"], {"a", "b"})
    assert [hit["chunkId"] for hit in result] == ["b", "a"]
    assert result[0]["score"] == 1 / 61 + 1 / 62


def test_grounded_answer_uses_exact_source_and_no_evidence_skips_model():
    async def scenario():
        retrieval = await DataBankRetrieval().retrieve("shared", [document()], "vacation")
        hit = retrieval["hits"][0]
        calls = []

        async def complete(messages):
            calls.append(messages)
            return json.dumps(
                {
                    "answer": "The policy grants fifteen days.",
                    "citations": [
                        {"chunkId": hit["chunkId"], "quote": "fifteen days of annual vacation"}
                    ],
                }
            )

        result = await answer_library_question("How much leave?", retrieval, complete)
        assert result["sources"][0]["blockIds"] == ["b000001"]
        assert result["sources"][0]["revision"] == "version-1"
        assert result["evaluation"]["semanticFaithfulness"] is None
        retrieval["hits"] = []
        declined = await answer_library_question("How much leave?", retrieval, complete)
        assert declined["evaluation"]["abstained"]
        assert len(calls) == 1

    asyncio.run(scenario())


def test_literal_original_question_rejects_a_background_only_citation():
    async def scenario():
        background = "The court reviewed the files."
        source = document()
        source["blocks"][0]["text"] = background + " The evidence was reviewed before publication."
        retrieval = await DataBankRetrieval().retrieve("shared", [source], "evidence")
        retrieval["lexicalEvidenceTerms"] = ["evidence"]

        async def complete(_messages):
            return json.dumps(
                {
                    "answer": "The court reviewed the files.",
                    "citations": [
                        {"chunkId": retrieval["hits"][0]["chunkId"], "quote": background}
                    ],
                }
            )

        with pytest.raises(AIServiceError) as failure:
            await answer_library_question("请引用提到evidence的英文原句。", retrieval, complete)
        assert failure.value.code == "invalid-library-answer"

    asyncio.run(scenario())


@pytest.mark.parametrize(
    "invalid", ["unknown-chunk", "invented-quote", "short-quote", "extra-field"]
)
def test_invented_citations_are_rejected(invalid):
    async def scenario():
        retrieval = await DataBankRetrieval().retrieve("shared", [document()], "vacation")
        citation = {
            "chunkId": retrieval["hits"][0]["chunkId"],
            "quote": "fifteen days of annual vacation",
        }
        if invalid == "unknown-chunk":
            citation["chunkId"] = "0" * 32
        elif invalid == "invented-quote":
            citation["quote"] = "thirty days of annual vacation"
        elif invalid == "short-quote":
            citation["quote"] = "days"
        else:
            citation["itemId"] = "forged"

        async def complete(_messages):
            return json.dumps({"answer": "Unsupported answer.", "citations": [citation]})

        with pytest.raises(AIServiceError) as failure:
            await answer_library_question("How much leave?", retrieval, complete)
        assert failure.value.code == "invalid-library-answer"

    asyncio.run(scenario())
