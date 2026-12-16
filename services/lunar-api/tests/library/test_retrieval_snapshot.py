"""The unified RAG snapshot follows current shared library publications only."""

import json
from contextlib import closing

import pytest

from lunar_api.common.errors import ServiceError
from lunar_api.repositories.library import contract_index
from lunar_api.services.search.library_qa import answer_library_question
from tests.library.test_shared_library import PDF, public_id, reviewed, uploaded, uploaded_pdf
from tests.library.test_shared_library import environment as environment


def test_all_document_types_enter_the_snapshot_and_pdf_is_reported_unreadable(environment):
    env = environment
    expected = set()
    for number in range(43):
        kind = ("law", "case", "contract", "report", "business", "other")[number % 6]
        item = uploaded(
            env.owner_library,
            env.owner,
            f"material-{number}.html",
            body=f"<h2>资料 {number}</h2><p>独立资料的条款内容 {number}</p>".encode(),
            kind=kind,
        )
        expected.add(public_id(env, env.owner, item["id"]))
    group = reviewed(env.member_library, env.member)
    expected.add(public_id(env, env.member, group["id"]))
    pdf_file = uploaded_pdf(env.member_library, env.member)
    pdf_id = public_id(env, env.member, pdf_file["id"])
    private, _ = env.owner_store.save_file(
        "private.html", "text/html", b"<p>Private attachment</p>"
    )
    snapshot = env.catalog.retrieval_snapshot()
    assert {document["itemId"] for document in snapshot["documents"]} == expected
    assert len(snapshot["documents"]) == 44
    assert all(len(document["revision"]) == 64 for document in snapshot["documents"])
    assert private["id"] not in str(snapshot)
    assert "Private attachment" not in str(snapshot)
    assert [item["itemId"] for item in snapshot["unreadable"]] == [pdf_id]


def test_general_snapshot_prefilters_chinese_bodies_and_preserves_exact_selection(
    environment, monkeypatch
):
    env = environment
    approval = uploaded(
        env.owner_library,
        env.owner,
        "工程操作指南.html",
        body="<p>生产变更需要技审审批和值班经理确认。</p>".encode(),
        kind="business",
    )
    rollback = uploaded(
        env.member_library,
        env.member,
        "技术应急手册.html",
        body="<p>生产变更的回滚准备包括脚本复核与演练。</p>".encode(),
        kind="report",
    )
    distractor = uploaded(
        env.owner_library,
        env.owner,
        "车辆准备清单.html",
        body="<p>出车前准备反光背心与便携灭火器。</p>".encode(),
    )
    uploaded(
        env.member_library,
        env.member,
        "档案归档流程.html",
        body="<p>档案依保管期限分类归档。</p>".encode(),
    )
    env.owner_store.save_file(
        "private.html",
        "text/html",
        "<p>生产变更审批和回滚准备的私有附件标记。</p>".encode(),
    )
    expected = {
        public_id(env, env.owner, approval["id"]),
        public_id(env, env.member, rollback["id"]),
    }
    distractor_id = public_id(env, env.owner, distractor["id"])
    monkeypatch.setattr(contract_index, "_MAX_QA_CANDIDATES", 2)

    snapshot = env.catalog.retrieval_snapshot("生产变更需要哪些审批和回滚准备？")
    assert snapshot["prefiltered"] is True
    assert {document["itemId"] for document in snapshot["documents"]} == expected
    assert "私有附件标记" not in str(snapshot)

    absent = env.catalog.retrieval_snapshot("陨石星尘")
    assert absent["prefiltered"] is True
    assert absent["documents"] == absent["unreadable"] == []

    explicit = env.catalog.retrieval_snapshot(
        "请概括《工程操作指南》《技术应急手册》《车辆准备清单》里的要求"
    )
    assert explicit["selection"] == "title"
    assert {document["itemId"] for document in explicit["documents"]} == expected | {distractor_id}

    by_id = env.catalog.retrieval_snapshot(f"资料ID：{distractor_id}的生产变更审批要求？")
    assert by_id["selection"] == "id"
    assert [document["itemId"] for document in by_id["documents"]] == [distractor_id]


def test_explicit_filename_selects_one_format_and_a_common_stem_selects_both(environment):
    env = environment
    group = reviewed(env.member_library, env.member, html_name="paired.htm", kind="contract")
    html_id = public_id(env, env.member, group["id"])
    pdf_file = uploaded_pdf(env.member_library, env.member, "paired.pdf", kind="contract")
    pdf_id = public_id(env, env.member, pdf_file["id"])

    for question in ("请概括《paired.PDF》", "请概括 paired.pdf 的内容", "请概括“paired.pdf”"):
        selected = env.catalog.retrieval_snapshot(question)
        assert selected["selection"] == "title"
        assert selected["documents"] == []
        assert [item["itemId"] for item in selected["unreadable"]] == [pdf_id]
        assert env.catalog.search_contracts("", "", question=question) == []

    selected = env.catalog.retrieval_snapshot("请概括 paired.htm 的内容")
    assert [item["itemId"] for item in selected["documents"]] == [html_id]
    assert selected["unreadable"] == []

    absent = env.catalog.retrieval_snapshot("请概括 paired.html 的内容")
    assert absent["selection"] == "title"
    assert absent["documents"] == absent["unreadable"] == []

    ambiguous = env.catalog.retrieval_snapshot("请概括《paired》")
    assert [item["itemId"] for item in ambiguous["documents"]] == [html_id]
    assert [item["itemId"] for item in ambiguous["unreadable"]] == [pdf_id]


def test_full_library_candidates_cover_native_and_translated_recovery_facets(
    environment, monkeypatch
):
    env = environment
    monkeypatch.setattr(contract_index, "_MAX_QA_CANDIDATES", 3)
    incident = uploaded(
        env.owner_library,
        env.owner,
        "事件响应规范.html",
        body="<p>确认高危安全事件后，应在二十四小时内完成上报。</p>".encode(),
    )
    restoration = uploaded(
        env.member_library,
        env.member,
        "Continuity agreement.html",
        body=b"<p>Disaster recovery: the recovery time objective (RTO) is two hours.</p>",
    )
    loss = uploaded(
        env.member_library,
        env.member,
        "Backup schedule.html",
        body=b"<p>The recovery point objective (RPO) is twenty-four hours.</p>",
    )
    for count in range(4):
        uploaded(
            env.owner_library,
            env.owner,
            f"供应商联络表{count}.html",
            body=f"<p>云服务供应商的上报流程和联络人仅供参考。第 {count} 版</p>".encode(),
        )
    env.owner_store.save_file(
        "unpublished.html",
        "text/html",
        b"<p>Unpublished recovery time objective and recovery point objective (RTO/RPO).</p>",
    )
    incident_id = public_id(env, env.owner, incident["id"])
    restore_id = public_id(env, env.member, restoration["id"])
    loss_id = public_id(env, env.member, loss["id"])

    bilingual = "供应商云服务的业务重启目标和数据副本容忍丢失时间分别是多少？"
    cross_document = "对比高危安全事件上报时限和云服务供应商承诺的灾难恢复时限。"
    with monkeypatch.context() as baseline:
        baseline.setattr(contract_index, "recovery_evidence_groups", lambda _question: ())
        original = env.catalog.retrieval_snapshot(cross_document)
        assert restore_id not in {doc["itemId"] for doc in original["documents"]}

    snapshot = env.catalog.retrieval_snapshot(bilingual)
    assert {doc["itemId"] for doc in snapshot["documents"]} >= {restore_id, loss_id}
    assert len(snapshot["documents"]) <= 3
    compared = env.catalog.retrieval_snapshot(cross_document)
    assert {doc["itemId"] for doc in compared["documents"]} >= {restore_id, incident_id}
    assert len(compared["documents"]) <= 3
    assert all("Unpublished" not in str(result) for result in (snapshot, compared))

    explicit = env.catalog.retrieval_snapshot(f"资料 ID：{incident_id}，{bilingual}")
    assert explicit["selection"] == "id"
    assert [doc["itemId"] for doc in explicit["documents"]] == [incident_id]


def test_english_source_requests_search_english_prose_and_preserve_exact_selection(environment):
    env = environment
    report = uploaded(
        env.owner_library,
        env.owner,
        "review-english-a.html",
        body=(
            b"<p>The court found the documentary evidence sufficient to meet the burden of proof."
            b"</p>"
        ),
        kind="report",
    )
    contract = uploaded(
        env.member_library,
        env.member,
        "review-english-b.html",
        body=b"<p>The court may consider documentary evidence submitted by either party.</p>",
        kind="contract",
    )
    chinese = uploaded(
        env.owner_library,
        env.owner,
        "evidence-report.html",
        body="<p>法院证据和举证责任：evidence 只是检索标签。</p>".encode(),
        kind="report",
    )
    ledger = uploaded(
        env.member_library,
        env.member,
        "review-english-c.html",
        body=b"<p>The audit trail links each transaction to its control ledger.</p>",
        kind="report",
    )
    report_id = public_id(env, env.owner, report["id"])
    contract_id = public_id(env, env.member, contract["id"])
    chinese_id = public_id(env, env.owner, chinese["id"])
    ledger_id = public_id(env, env.member, ledger["id"])

    def ids(snapshot):
        return {document["itemId"] for document in snapshot["documents"]}

    question = "用资料库里的英文原文，说明法院如何看待证据或举证责任，并注明对应出处。"
    snapshot = env.catalog.retrieval_snapshot(
        question, search_terms=("证据效力", "judicial evidence")
    )
    assert ids(snapshot) == {report_id, contract_id}
    assert set(snapshot["query_terms"]) >= {"evidence", "burden of proof", "judicial evidence"}
    assert "证据效力" not in snapshot["query_terms"]
    assert set(snapshot["lexical_evidence_terms"]) >= {"evidence", "burden of proof"}

    report_only = env.catalog.retrieval_snapshot("请引用英文报告中的 evidence 原文。")
    assert ids(report_only) == {report_id}
    assert report_only["lexical_evidence_terms"] == ["evidence"]

    raw = env.catalog.retrieval_snapshot("How did the court evaluate the evidence?")
    assert ids(raw) == {report_id, contract_id}

    raw_keywords = env.catalog.retrieval_snapshot("control ledger")
    assert ids(raw_keywords) == {ledger_id}
    assert raw_keywords["query_terms"] == ["control", "ledger"]
    assert "lexical_evidence_terms" not in raw_keywords

    translated = env.catalog.retrieval_snapshot(
        "请在英文报告里找会计凭证记录。", search_terms=("control ledger", "会计凭证")
    )
    assert ids(translated) == {ledger_id}
    assert "control ledger" in translated["query_terms"]

    mixed = env.catalog.retrieval_snapshot(
        "请从中英文资料比较法院如何看待证据或举证责任。", search_terms=("evidence",)
    )
    assert ids(mixed) == {report_id, contract_id, chinese_id}
    assert "query_terms" not in mixed
    assert "lexical_evidence_terms" not in mixed

    explicit = env.catalog.retrieval_snapshot(f"资料 ID：{chinese_id}，{question}")
    assert explicit["selection"] == "id"
    assert ids(explicit) == {chinese_id}
    assert "query_terms" not in explicit
    assert "lexical_evidence_terms" not in explicit
    assert explicit["scope"] != snapshot["scope"]
    assert explicit["library_scope"] == snapshot["library_scope"]

    explicit_literal = env.catalog.retrieval_snapshot(
        f"资料 ID：{report_id}，请引用英文报告中提到evidence的原句。"
    )
    assert ids(explicit_literal) == {report_id}
    assert explicit_literal["lexical_evidence_terms"] == ["evidence"]

    exact_contract = env.catalog.retrieval_snapshot(
        f"资料 ID：{contract_id}，请引用合同原文。", require_explicit_contract=True
    )
    assert ids(exact_contract) == {contract_id}
    for unresolved in (
        "请列出合同的付款原文。",
        f"资料 ID：{report_id}，请引用原文。",
    ):
        scoped = env.catalog.retrieval_snapshot(unresolved, require_explicit_contract=True)
        assert not scoped["documents"]


@pytest.mark.anyio
async def test_original_report_search_excludes_structured_summaries_and_keeps_source_positions(
    environment,
):
    env = environment
    sentence = "The committee received documentary evidence at its hearing."
    list_item = "(ii) Procedural laws and the Evidence Act;"
    generated = "The evidence conclusively proves the allegations."
    report = uploaded(
        env.owner_library,
        env.owner,
        "evidence-report.html",
        body=(
            '<div data-type="point_of_law"><div data-type="pol_summary">'
            f'<div data-type="summary"><h2>Supplemental overview</h2><p>{generated}</p></div>'
            f'<div data-type="reference_sentences"><ul><li>{sentence}</li></ul></div>'
            '</div></div><div data-type="opinion_major"><h2>Findings</h2>'
            f"<p>{sentence}</p><ol><li>{list_item}</li></ol></div>"
        ).encode(),
        kind="report",
    )
    uploaded(
        env.member_library,
        env.member,
        "evidence-policy.html",
        body=b"<p>The main evidence is this business policy.</p>",
        kind="business",
    )
    question = "请找出英文报告中提到 evidence 的具体句子，并逐条引用英文原文。"
    snapshot = env.catalog.retrieval_snapshot(question)
    (document,) = snapshot["documents"]
    assert document["itemId"] == public_id(env, env.owner, report["id"])
    assert any(block["text"] == generated and block["supplemental"] for block in document["blocks"])

    async def complete(messages):
        evidence = json.loads(messages[-1]["content"])["evidence"]
        assert generated not in str(evidence)
        assert "Supplemental overview" not in str(evidence)
        by_text = {hit["text"]: hit for hit in evidence}
        return json.dumps(
            {
                "answer": "The report mentions the hearing and the Evidence Act.",
                "citations": [
                    {"chunkId": by_text[quote]["chunkId"], "quote": quote}
                    for quote in (sentence, list_item)
                ],
            }
        )

    result = await answer_library_question(
        env.catalog.retrieval_snapshot, env.catalog.validate_retrieval_snapshot, question, complete
    )
    assert result["retrieval"]["documentCount"] == 1
    first, second = result["sources"]
    assert first["text"] == sentence
    assert first["section"] == "Findings"
    assert first["location"]["matchCount"] == 2
    assert first["location"]["occurrence"] == 1
    assert second["text"] == list_item
    assert second["revision"] == document["revision"]


def test_snapshot_reuses_content_rows_and_exact_selectors_precede_any_candidate_limit(
    environment, monkeypatch
):
    env = environment
    first = uploaded(env.owner_library, env.owner, "first.html", kind="business")
    second = uploaded(env.member_library, env.member, "second.html", kind="report")
    identifier = public_id(env, env.member, second["id"])
    snapshot = env.catalog.retrieval_snapshot()
    original = {document["itemId"]: document for document in snapshot["documents"]}

    def no_reparse(_source):
        pytest.fail("Unchanged document content must not be parsed again")

    monkeypatch.setattr(env.catalog.contract_index, "_blocks", no_reparse)
    selected = env.catalog.retrieval_snapshot(f"资料ID：{identifier}的要求是什么？")
    assert [document["itemId"] for document in selected["documents"]] == [identifier]
    env.member_library.rename(second["id"], "更名后的报告")
    changed = env.catalog.retrieval_snapshot("请概括《更名后的报告》")
    assert changed["selection"] == "title"
    assert changed["documents"][0]["itemId"] == identifier
    assert changed["documents"][0]["revision"] != original[identifier]["revision"]
    assert changed["documents"][0]["blocks"] == original[identifier]["blocks"]
    assert env.catalog.retrieval_snapshot("请概括《不存在的报告》")["documents"] == []
    assert env.owner_store.file_path(first["htmlFileId"]).is_file()


def test_snapshot_rechecks_save_and_delete_and_removes_only_derived_rows(environment):
    env = environment
    group = reviewed(env.member_library, env.member)
    identifier = public_id(env, env.member, group["id"])
    snapshot = env.catalog.retrieval_snapshot()
    env.catalog.validate_retrieval_snapshot(snapshot["documents"])
    env.member_store.update_html_document(
        group["htmlDocumentId"],
        "<p>当前版本的审批条件为主管复核。</p>",
        expected_version=group["htmlVersion"],
    )
    with pytest.raises(ServiceError) as changed:
        env.catalog.validate_retrieval_snapshot(snapshot["documents"])
    assert changed.value.status == 409
    refreshed = env.catalog.retrieval_snapshot()
    assert refreshed["documents"][0]["blocks"][0]["text"] == "当前版本的审批条件为主管复核。"
    assert refreshed["documents"][0]["revision"] != snapshot["documents"][0]["revision"]
    assert refreshed["documents"][0]["itemId"] == identifier
    env.member_library.delete(group["id"])
    with pytest.raises(ServiceError) as deleted:
        env.catalog.validate_retrieval_snapshot(refreshed["documents"])
    assert deleted.value.status == 409
    assert env.catalog.retrieval_snapshot()["documents"] == []
    with closing(env.database.connect("search")) as db:
        assert db.execute("SELECT count(*) FROM data_bank_contracts").fetchone()[0] == 0


def test_pdf_without_text_is_reported_without_claiming_full_text_coverage(environment):
    env = environment
    item = env.owner_library.upload(
        [("scan.pdf", "application/pdf", PDF)],
        "report",
        uploader=env.owner,
    )["items"][0]
    identifier = public_id(env, env.owner, item["id"])
    snapshot = env.catalog.retrieval_snapshot(f"资料ID：{identifier}的结论是什么？")
    assert snapshot["documents"] == []
    assert snapshot["unreadable"][0]["itemId"] == identifier
    assert snapshot["unreadable"][0]["fileType"] == "application/pdf"
    assert env.owner_store.file_path(item["sourceId"]).read_bytes() == PDF


def test_snapshot_rechecks_publication_after_reading_cached_sources(environment, monkeypatch):
    env = environment
    item = uploaded(
        env.owner_library,
        env.owner,
        "withdrawn.html",
        body="<p>验收审批由主管复核。</p>".encode(),
        kind="business",
    )
    index = env.catalog.contract_index
    refresh = index._refresh

    def revoke_after_sources(db, sources, *, include_related=False):
        refresh(db, sources, include_related=include_related)
        with closing(env.database.connect("documents")) as documents, documents:
            documents.execute("DELETE FROM library_files WHERE file_id=?", (item["htmlFileId"],))

    monkeypatch.setattr(index, "_refresh", revoke_after_sources)
    with pytest.raises(ServiceError) as revoked:
        env.catalog.retrieval_snapshot("验收审批需要谁复核？")
    assert revoked.value.status == 409
    # Metadata is still listable, so this specifically exercises the fresh
    # publication check rather than relying on a deleted file or changed title.
    assert env.owner_library.list_item(item["id"]) is not None
    assert env.owner_store.file_path(item["htmlFileId"]).is_file()


def test_snapshot_skips_an_oversized_high_ranked_candidate(environment, monkeypatch):
    env = environment
    monkeypatch.setattr(contract_index, "_MAX_QA_BYTES", 350)
    large = uploaded(
        env.owner_library,
        env.owner,
        "总则采购验收审批指南.html",
        body=f"<p>采购验收审批{'需查对照记录。' * 80}</p>".encode(),
        kind="business",
    )
    small = uploaded(
        env.member_library,
        env.member,
        "流转职责.html",
        body="<p>采购验收审批由技术主管负责。</p>".encode(),
        kind="business",
    )
    large_id = public_id(env, env.owner, large["id"])
    small_id = public_id(env, env.member, small["id"])
    snapshot = env.catalog.retrieval_snapshot("采购验收审批由谁负责？")
    assert snapshot["prefiltered"] is True
    assert [item["itemId"] for item in snapshot["documents"]] == [small_id]
    exact = env.catalog.retrieval_snapshot(f"资料 ID：{large_id}，请概括要求。")
    assert [item["itemId"] for item in exact["documents"]] == [large_id]


@pytest.mark.anyio
async def test_colloquial_payment_question_finds_formal_clause_within_snapshot_budget(
    environment, monkeypatch
):
    env = environment
    monkeypatch.setattr(contract_index, "_MAX_QA_CANDIDATES", 1)
    monkeypatch.setattr(contract_index, "_MAX_QA_BYTES", 400)
    clause = "本合同价款分三期支付。尾款须在项目验收合格且乙方提交结算资料后支付。"
    payment = uploaded(
        env.member_library,
        env.member,
        "系统运维服务协议.html",
        body=f"<p>{clause}</p>".encode(),
        kind="contract",
    )
    uploaded(
        env.owner_library,
        env.owner,
        "交付验收付款结算细则.html",
        body=f"<p>{'交付验收后办理付款、支付及结算。' * 80}</p>".encode(),
        kind="business",
    )
    distractor = uploaded(
        env.owner_library,
        env.owner,
        "仓库手册.html",
        body="<p>车辆进场必须满足限高门槛，最后一辆车离场时核对标签。</p>".encode(),
        kind="business",
    )
    env.owner_store.save_file(
        "private.html",
        "text/html",
        "<p>交付验收、付款支付和结算：私有附件标记。</p>".encode(),
    )
    question = "供应方交活之后，钱分几次打？最后那笔要满足什么门槛？"
    snapshot = env.catalog.retrieval_snapshot(question)
    assert snapshot["prefiltered"] is True
    (document,) = snapshot["documents"]
    assert document["itemId"] == public_id(env, env.member, payment["id"])
    assert [block["text"] for block in document["blocks"]] == [clause]

    async def complete(messages):
        request = json.loads(messages[-1]["content"])
        assert request["question"] == question
        (hit,) = request["evidence"]
        assert hit["text"] == clause
        return json.dumps(
            {
                "answer": "合同分三期付款，尾款要求验收合格且乙方提交结算资料。",
                "citations": [{"chunkId": hit["chunkId"], "quote": clause}],
            },
            ensure_ascii=False,
        )

    result = await answer_library_question(
        env.catalog.retrieval_snapshot, env.catalog.validate_retrieval_snapshot, question, complete
    )
    assert result["retrieval"]["documentCount"] == 1
    (source,) = result["sources"]
    assert source["itemId"] == document["itemId"]
    assert source["revision"] == document["revision"]
    assert source["location"]["quote"] == clause

    exact_id = public_id(env, env.owner, distractor["id"])
    exact = env.catalog.retrieval_snapshot(f"资料 ID：{exact_id}，{question}")
    assert exact["selection"] == "id"
    assert [item["itemId"] for item in exact["documents"]] == [exact_id]


def test_unreadable_title_hits_do_not_crowd_out_readable_evidence(environment, monkeypatch):
    env = environment
    monkeypatch.setattr(contract_index, "_MAX_QA_CANDIDATES", 1)
    env.owner_library.upload(
        [
            ("采购验收影印件.pdf", "application/pdf", PDF),
            ("采购验收扫描件.pdf", "application/pdf", PDF + b"\n"),
        ],
        "business",
        uploader=env.owner,
    )
    readable = uploaded(
        env.member_library,
        env.member,
        "流转职责.html",
        body="<p>采购验收由技术主管复核。</p>".encode(),
        kind="business",
    )
    expected = public_id(env, env.member, readable["id"])
    snapshot = env.catalog.retrieval_snapshot("采购验收需要谁复核？")
    assert [item["itemId"] for item in snapshot["documents"]] == [expected]
