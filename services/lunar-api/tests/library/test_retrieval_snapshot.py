"""The unified RAG snapshot follows current shared library publications only."""

import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier, Event

import pytest

from lunar_api.common.errors import ServiceError
from lunar_api.repositories.library import contract_index
from lunar_api.services.library.preindex import retrieval_document
from lunar_api.services.search.contract_answers import answer_contract_question
from lunar_api.services.search.library_qa import answer_library_question
from lunar_api.services.search.material_answers import answer_material_lookup
from lunar_api.services.search.material_document import answer_material_document
from lunar_api.storage.database import PostgresDatabase
from tests.library.test_risk_dashboard import text_pdf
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


@pytest.mark.parametrize("preindex_first", [True, False])
def test_pdf_text_is_shared_by_full_search_preindex_and_scoped_qa(
    environment, monkeypatch, preindex_first
):
    env = environment
    pages = ("Process summary for the pilot.", "Approval requires the ferrite checklist.")
    (pdf,) = env.member_library.upload(
        [("process-notes.pdf", "application/pdf", text_pdf(*pages))],
        "report",
        uploader=env.member,
    )["items"]
    item_id = public_id(env, env.member, pdf["id"])
    index = env.catalog.contract_index
    extracted = []
    original_extract = contract_index.read_pdf_blocks

    def trace_extraction(path, digest):
        assert not index._lock.locked()
        extracted.append(digest)
        return original_extract(path, digest)

    monkeypatch.setattr(contract_index, "read_pdf_blocks", trace_extraction)
    if not preindex_first:
        (found,) = env.catalog.retrieval_snapshot("ferrite")["documents"]
        assert found["itemId"] == item_id
    _, preindexed = index.preindex_snapshot(env.member["id"], pdf["id"])
    selected = env.catalog.retrieval_snapshot("哪种核对清单必须通过？", item_id=item_id)
    assert selected["selection"] == "scope"
    assert selected["documents"] == [preindexed]
    assert preindexed["pdfVersion"] == pdf["pdfVersion"]
    assert preindexed["revision"] == index.preindex_revision(pdf)
    assert [(block["page"], block["text"]) for block in preindexed["blocks"]] == [
        (1, pages[0]),
        (2, pages[1]),
    ]
    payload = retrieval_document(preindexed)
    assert "pdfVersion" not in payload
    assert all("page" not in block for block in payload["blocks"])

    for question in ("ferrite", "请概括 process-notes.pdf 的内容", f"资料 ID {item_id}"):
        unscoped = env.catalog.retrieval_snapshot(question)
        assert unscoped["documents"] == [preindexed]
        assert unscoped["unreadable"] == []
    (related,) = env.catalog.search_related("ferrite")["items"]
    assert related["pdfVersion"] == pdf["pdfVersion"]
    assert related["blocks"][related["matchedBlock"]]["page"] == 2

    env.member_library.rename(pdf["id"], "renamed process notes")
    (renamed,) = env.catalog.retrieval_snapshot("核对清单", item_id=item_id)["documents"]
    assert renamed["revision"] != preindexed["revision"]
    assert renamed["pdfVersion"] == preindexed["pdfVersion"]
    assert renamed["blocks"] == preindexed["blocks"]
    assert env.catalog.retrieval_snapshot("ferrite")["documents"] == [renamed]
    assert extracted == [pdf["sourceId"]]
    env.member_library.delete(pdf["id"])
    with pytest.raises(ServiceError) as removed:
        env.catalog.validate_retrieval_snapshot([renamed])
    assert removed.value.status == 409
    assert env.catalog.retrieval_snapshot("ferrite")["documents"] == []
    assert env.catalog.search_related("ferrite")["total"] == 0


def test_pdf_preindex_and_full_search_share_one_extraction(environment, monkeypatch):
    env = environment
    (item,) = env.owner_library.upload(
        [("notes.pdf", "application/pdf", text_pdf("The cobalt checklist."))],
        "report",
        uploader=env.owner,
    )["items"]
    index = env.catalog.contract_index
    both_missed = Barrier(2, timeout=10)
    build, parse = index._index_pdf, index._pdf_blocks
    extracted = []

    def race(key, source):
        both_missed.wait()
        return build(key, source)

    def count(source):
        extracted.append(source.file_id)
        return parse(source)

    monkeypatch.setattr(index, "_index_pdf", race)
    monkeypatch.setattr(index, "_pdf_blocks", count)
    with ThreadPoolExecutor(max_workers=2) as workers:
        preindex = workers.submit(index.preindex_snapshot, env.owner["id"], item["id"])
        query = workers.submit(env.catalog.retrieval_snapshot, "cobalt")
        assert query.result(timeout=15)["documents"] == [preindex.result(timeout=15)[1]]
    assert extracted == [item["sourceId"]]


def test_unpublished_pdf_is_not_indexed_after_extraction(environment, monkeypatch):
    env = environment
    (item,) = env.owner_library.upload(
        [("notes.pdf", "application/pdf", text_pdf("The cobalt checklist."))],
        "report",
        uploader=env.owner,
    )["items"]
    index = env.catalog.contract_index
    parse = index._pdf_blocks

    def withdraw(source):
        blocks = parse(source)
        env.owner_library.delete(item["id"])
        return blocks

    monkeypatch.setattr(index, "_pdf_blocks", withdraw)
    with pytest.raises(ServiceError) as removed:
        env.catalog.retrieval_snapshot("cobalt")
    assert removed.value.status == 409
    with closing(env.database.connect("search")) as db:
        assert db.execute("SELECT count(*) FROM data_bank_contracts").fetchone() == (0,)
    assert env.catalog.retrieval_snapshot("cobalt")["documents"] == []


@pytest.mark.parametrize("has_cache", [True, False])
def test_old_pdf_index_is_backfilled_on_first_body_search(environment, monkeypatch, has_cache):
    env = environment
    (item,) = env.owner_library.upload(
        [("records.pdf", "application/pdf", text_pdf("Overview.", "Cobalt checklist."))],
        "report",
        uploader=env.owner,
    )["items"]
    index = env.catalog.contract_index
    key = env.owner["id"], item["id"]
    with index._transaction() as db:
        cached = None
        if has_cache:
            blocks = index._pdf_blocks(index._current_source(key))
            cached = json.dumps(blocks)
            monkeypatch.setattr(index, "_pdf_blocks", lambda _: pytest.fail("cached PDF reparsed"))
        db.execute(
            "INSERT INTO data_bank_contracts (owner_id,local_id,revision,body,blocks,pdf_blocks) "
            "VALUES (?, ?, ?, 'u', '[]', ?::jsonb)",
            (*key, "pdf-text-v1:" + item["sourceId"], cached),
        )
    (document,) = env.catalog.retrieval_snapshot("Cobalt")["documents"]
    assert document["pdfVersion"] == item["pdfVersion"]
    assert document["blocks"][1]["page"] == 2
    assert document == index.preindex_snapshot(*key)[1]


@pytest.mark.anyio
async def test_pdf_body_matches_drive_contract_and_company_lookups(environment):
    env = environment
    parties = "This agreement is between Lunar Technologies and Cobalt Systems."
    fee = "The service fee is USD 12000."
    (item,) = env.member_library.upload(
        [("terms.pdf", "application/pdf", text_pdf("Overview.", parties, fee))],
        "contract",
        uploader=env.member,
    )["items"]
    item_id = public_id(env, env.member, item["id"])
    env.owner_library.upload(
        [("other.pdf", "application/pdf", text_pdf(parties, "An unrelated estimate."))],
        "report",
        uploader=env.owner,
    )
    env.owner_store.save_file("private.pdf", "application/pdf", text_pdf(parties, "Private."))

    async def complete(messages):
        evidence = json.loads(messages[-1]["content"])["evidence"]
        ids = {entry["text"]: entry["id"] for entry in evidence}
        return json.dumps(
            {
                "partyCitationIds": [ids[parties]],
                "points": [{"text": fee, "citationIds": [ids[fee]]}],
            }
        )

    contract = await answer_contract_question(
        env.catalog.search_contracts,
        "Lunar Technologies",
        "Cobalt Systems",
        "What is the service fee under the contract with Cobalt Systems?",
        complete,
    )
    (source,) = contract["sources"]
    assert (source["itemId"], source["page"], source["pdfVersion"]) == (
        item_id,
        3,
        item["pdfVersion"],
    )
    lookup = await answer_material_lookup(env.catalog.search_related, "Cobalt Systems")
    assert lookup["total"] == 2
    assert {entry["page"] for entry in lookup["sources"]} == {1, 2}
    assert all(entry["match"] == "body" for entry in lookup["sources"])
    exact = env.catalog.retrieval_snapshot(f"资料 ID {item_id}", require_explicit_contract=True)
    assert [doc["itemId"] for doc in exact["documents"]] == [item_id]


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


def test_unchanged_candidate_snapshots_rank_in_parallel(environment, monkeypatch):
    env = environment
    item = uploaded(
        env.owner_library,
        env.owner,
        "shared-rule.html",
        body="<p>验收审批由主管复核。</p>".encode(),
    )
    identifier = public_id(env, env.owner, item["id"])
    question = "验收审批需要谁复核？"
    expected = env.catalog.retrieval_snapshot(question)
    assert [doc["itemId"] for doc in expected["documents"]] == [identifier]

    index = env.catalog.contract_index
    rank = index._qa_candidates
    readers = Barrier(2, timeout=10)

    def rank_together(db, *args, **kwargs):
        assert db.execute("SHOW transaction_isolation").fetchone() == ("repeatable read",)
        assert db.execute("SHOW transaction_read_only").fetchone() == ("on",)
        readers.wait()
        return rank(db, *args, **kwargs)

    monkeypatch.setattr(index, "_qa_candidates", rank_together)
    with ThreadPoolExecutor(max_workers=2) as workers:
        first = workers.submit(env.catalog.retrieval_snapshot, question)
        second = workers.submit(env.catalog.retrieval_snapshot, question)
        assert first.result(timeout=15) == second.result(timeout=15) == expected


def test_hot_readers_share_only_scans_started_after_they_queued(environment, monkeypatch):
    env = environment
    lookup = env.catalog.retrieval_snapshot
    for name in ("alpha", "bravo"):
        uploaded(env.owner_library, env.owner, f"{name}.html", body=f"<p>{name}</p>".encode())
    first_id, second_id = (doc["itemId"] for doc in lookup()["documents"])
    index = env.catalog.contract_index
    lock, read = index._lock, index._sources
    queued = Barrier(2, timeout=10)
    scanning, late_arrival = Event(), Event()
    scans = []

    class ObservedLock:
        def __enter__(self):
            if scanning.is_set():
                late_arrival.set()
            else:
                queued.wait()
            lock.acquire()

        def __exit__(self, *_):
            lock.release()

    def observe_scan():
        sources = read()
        scans.append(sources)
        if len(scans) == 1:
            scanning.set()
            assert late_arrival.wait(timeout=10)
        return sources

    def select(identifier):
        (doc,) = lookup(f"资料 ID：{identifier}")["documents"]
        return doc["itemId"]

    monkeypatch.setattr(index, "_lock", ObservedLock())
    monkeypatch.setattr(index, "_sources", observe_scan)
    with ThreadPoolExecutor(max_workers=3) as workers:
        first = workers.submit(select, first_id)
        second = workers.submit(select, second_id)
        assert scanning.wait(timeout=10)
        late = workers.submit(select, first_id)
        assert first.result(timeout=15) == late.result(timeout=15) == first_id
        assert second.result(timeout=15) == second_id
    assert len(scans) == 2
    assert select(second_id) == second_id
    assert len(scans) == 3


def test_hot_selection_reloads_the_catalog_if_a_publication_changes_it(environment, monkeypatch):
    env = environment
    uploaded(env.owner_library, env.owner)
    initial = env.catalog.retrieval_snapshot()["documents"]
    expected = {doc["itemId"] for doc in initial}
    index = env.catalog.contract_index
    select = index._snapshot_selection

    def publish_during_selection(*args):
        monkeypatch.setattr(index, "_snapshot_selection", select)
        assert not index._lock.locked()
        item = uploaded(env.member_library, env.member, "additional.html", body=b"<p>New rule</p>")
        expected.add(public_id(env, env.member, item["id"]))
        env.catalog.invalidate(env.member["id"])
        return select(*args)

    monkeypatch.setattr(index, "_snapshot_selection", publish_during_selection)
    documents = env.catalog.retrieval_snapshot()["documents"]
    assert len(expected) == 2
    assert {doc["itemId"] for doc in documents} == expected


def test_hot_rank_and_blocks_share_snapshot_and_external_index_change_is_repaired(
    environment, monkeypatch
):
    env = environment
    item = uploaded(
        env.owner_library,
        env.owner,
        "approved-rule.html",
        body="<p>验收审批由主管复核。</p>".encode(),
    )
    question = "验收审批需要谁复核？"
    expected = env.catalog.retrieval_snapshot(question)
    assert len(expected["documents"]) == 1

    index = env.catalog.contract_index
    rank = index._qa_candidates
    ranked, resume = Event(), Event()

    def pause_after_ranking(db, *args, **kwargs):
        keys = rank(db, *args, **kwargs)
        ranked.set()
        assert resume.wait(timeout=10)
        return keys

    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=1) as workers:
        patch.setattr(index, "_qa_candidates", pause_after_ranking)
        reader = workers.submit(env.catalog.retrieval_snapshot, question)
        try:
            assert ranked.wait(timeout=10)
            with closing(env.database.connect("search")) as db, db:
                # Simulate a committed index update from another process, without a
                # local catalog invalidation. The in-flight transaction keeps its view.
                db.execute(
                    "UPDATE data_bank_contracts SET revision=?,blocks=?::jsonb "
                    "WHERE owner_id=? AND local_id=?",
                    ("externally-stale", "[]", env.owner["id"], item["id"]),
                )
        finally:
            resume.set()
        assert reader.result(timeout=15) == expected

    assert env.catalog.retrieval_snapshot(question) == expected
    with closing(env.database.connect("search")) as db:
        (revision,) = db.execute(
            "SELECT revision FROM data_bank_contracts WHERE owner_id=? AND local_id=?",
            (env.owner["id"], item["id"]),
        ).fetchone()
    assert revision == contract_index._INDEX_VERSION + item["htmlFileId"]


def test_hot_snapshot_rechecks_publication_withdrawn_during_ranking(environment, monkeypatch):
    env = environment
    item = uploaded(
        env.owner_library,
        env.owner,
        "active-rule.html",
        body="<p>验收审批由主管复核。</p>".encode(),
    )
    question = "验收审批需要谁复核？"
    assert env.catalog.retrieval_snapshot(question)["documents"]

    index = env.catalog.contract_index
    rank = index._qa_candidates
    ranked, resume = Event(), Event()

    def pause_after_ranking(db, *args, **kwargs):
        keys = rank(db, *args, **kwargs)
        ranked.set()
        assert resume.wait(timeout=10)
        return keys

    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=1) as workers:
        patch.setattr(index, "_qa_candidates", pause_after_ranking)
        reader = workers.submit(env.catalog.retrieval_snapshot, question)
        try:
            assert ranked.wait(timeout=10)
            with closing(env.database.connect("documents")) as documents, documents:
                documents.execute(
                    "DELETE FROM library_files WHERE file_id=?", (item["htmlFileId"],)
                )
        finally:
            resume.set()
        with pytest.raises(ServiceError) as withdrawn:
            reader.result(timeout=15)
    assert withdrawn.value.status == 409
    assert env.catalog.retrieval_snapshot(question)["documents"] == []


def test_scoped_ready_snapshot_completes_while_index_writer_is_open(environment):
    env = environment
    item = uploaded(env.member_library, env.member, "scoped-rule.html")
    identifier = public_id(env, env.member, item["id"])
    question = "请概括这份资料。"
    expected = env.catalog.retrieval_snapshot(question, item_id=identifier)
    assert [doc["itemId"] for doc in expected["documents"]] == [identifier]

    with ThreadPoolExecutor(max_workers=1) as workers:
        with env.catalog.contract_index._transaction():
            reader = workers.submit(env.catalog.retrieval_snapshot, question, item_id=identifier)
            assert reader.result(timeout=10) == expected


@pytest.mark.anyio
@pytest.mark.parametrize("route", ["contract", "document", "lookup"])
@pytest.mark.parametrize("change", ["save", "delete"])
async def test_answer_cannot_publish_after_original_changes(environment, route, change):
    env = environment
    body = "<p>甲方为月光科技公司，乙方为北辰工作室。</p><p>服务费为八十万元。</p>"
    item = uploaded(env.member_library, env.member, body=body.encode(), kind="contract")
    item_id = public_id(env, env.member, item["id"])
    view = env.catalog.for_user(env.owner, env.owner_library)
    validate = env.catalog.validate_retrieval_snapshot
    question = "和北辰工作室的服务费是多少？"

    async def mutate(operation, payload):
        if change == "save":
            env.member_store.update_html_document(
                item["htmlDocumentId"],
                "<p>服务费已改为九十万元。</p>",
                expected_version=item["htmlVersion"],
            )
        else:
            env.member_library.delete(item["id"])
        if operation == "search.document_answer":
            return {"content": "服务费为八十万元。", "metadata": {"blockIds": ["b000002"]}}
        return {
            "sources": [{"id": "C1", "text": "服务费为八十万元。", "itemId": item_id}],
            "summary": {"conclusion": "服务费为八十万元。", "points": []},
        }

    with pytest.raises(ServiceError) as stale:
        if route == "contract":
            await answer_contract_question(
                env.catalog.search_contracts,
                "月光科技公司",
                "北辰工作室",
                question,
                None,
                remote=mutate,
                validate=validate,
            )
        elif route == "lookup":
            await answer_material_lookup(
                env.catalog.search_related, "北辰工作室", remote=mutate, validate=validate
            )
        else:
            await answer_material_document(
                lambda identifier: view.detail(identifier, for_answer=True),
                item_id,
                question,
                [],
                {},
                None,
                remote=mutate,
                validate=validate,
            )
    assert stale.value.status == 409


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


def test_single_owner_html_rechecks_use_one_fresh_read_and_keep_bindings_private(
    environment, monkeypatch
):
    env = environment
    items = [
        uploaded(env.member_library, env.member, f"rule-{n}.html", body=f"<p>Rule {n}</p>".encode())
        for n in range(2)
    ]
    documents = env.catalog.retrieval_snapshot()["documents"]
    assert len(documents) == 2
    wire = json.dumps([documents, [retrieval_document(doc) for doc in documents]])
    assert env.member["id"] not in wire and env.member["storagePrefix"] not in wire
    assert all(item["htmlDocumentId"] not in wire for item in items)

    reads = []
    read_rows = PostgresDatabase.read_rows

    def record(database, *args, **kwargs):
        reads.append(database.schema_prefix)
        return read_rows(database, *args, **kwargs)

    monkeypatch.setattr(PostgresDatabase, "read_rows", record)
    for expected in range(1, 4):
        env.catalog.validate_retrieval_snapshot(documents)
        assert len(reads) == expected

    with closing(env.member_database.connect("documents")) as db, db:
        db.execute("DELETE FROM library_files WHERE file_id=?", (items[0]["htmlFileId"],))
    with pytest.raises(ServiceError) as withdrawn:
        env.catalog.validate_retrieval_snapshot(documents)
    assert withdrawn.value.status == 409


@pytest.mark.parametrize("evicted", [False, True])
def test_single_owner_html_recheck_rejects_swapped_public_mappings(
    environment, monkeypatch, evicted
):
    env = environment
    # Isolate identity checks: even identical content revisions cannot justify a remapped ID.
    monkeypatch.setattr(contract_index._Source, "snapshot_revision", "same-revision")
    first = uploaded(env.owner_library, env.owner)
    second = uploaded(env.owner_library, env.owner, "other.html", body=b"<p>Another rule</p>")
    documents = env.catalog.retrieval_snapshot()["documents"]
    assert len(documents) == 2
    env.catalog.validate_retrieval_snapshot(documents)
    if evicted:
        # The root pool is owned by the platform, so dropping its cached view is sufficient.
        env.catalog._libraries.pop(env.owner["id"])

    # Both IDs and both documents still exist, but their pairings have changed.
    with env.auth.transaction() as db:
        db.executemany(
            "UPDATE library_item_ids SET local_id=? WHERE owner_id=? AND local_id=?",
            [
                ("temporary", env.owner["id"], first["id"]),
                (first["id"], env.owner["id"], second["id"]),
                (second["id"], env.owner["id"], "temporary"),
            ],
        )
    with pytest.raises(ServiceError) as remapped:
        env.catalog.validate_retrieval_snapshot(documents)
    assert remapped.value.status == 409


@pytest.mark.anyio
@pytest.mark.parametrize("after_call", [0, 1, 2])
async def test_single_owner_html_rename_stops_at_next_qa_boundary(environment, after_call):
    env = environment
    item = uploaded(env.member_library, env.member)
    snapshot = env.catalog.retrieval_snapshot()
    assert len(snapshot["documents"]) == 1
    calls = []

    def rename_if_due():
        if len(calls) == after_call:
            env.member_library.rename(item["id"], "Changed during QA")

    async def remote(operation, payload):
        calls.append(operation)
        rename_if_due()
        if operation == "search.library_retrieve":
            return {"mode": "hybrid", "hits": []}
        return {"summary": {"conclusion": "", "points": [], "limitations": ""}, "sources": []}

    rename_if_due()
    with pytest.raises(ServiceError) as changed:
        await answer_library_question(
            lambda question: snapshot,
            env.catalog.validate_retrieval_snapshot,
            "What does the rule say?",
            None,
            remote=remote,
        )
    assert changed.value.status == 409
    assert calls == ["search.library_retrieve", "search.library_answer"][:after_call]


@pytest.mark.parametrize("change", ["owner", "storage"])
def test_single_owner_html_recheck_rejects_registry_changes(environment, change):
    env = environment
    uploaded(env.owner_library, env.owner)
    documents = env.catalog.retrieval_snapshot()["documents"]
    assert len(documents) == 1
    env.catalog.validate_retrieval_snapshot(documents)
    with env.auth.transaction() as db:
        if change == "owner":
            db.execute(
                "UPDATE library_item_ids SET owner_id=? WHERE id=?",
                (env.member["id"], documents[0]["itemId"]),
            )
        else:
            db.execute(
                "UPDATE users SET storage_prefix=? WHERE id=?",
                ("user_" + env.owner["id"][:24], env.owner["id"]),
            )
    with pytest.raises(ServiceError) as changed:
        env.catalog.validate_retrieval_snapshot(documents)
    assert changed.value.status == 409


def test_snapshot_revalidation_batches_owners_and_rechecks_publication(environment, monkeypatch):
    env = environment
    owner_items = [
        uploaded(
            env.owner_library,
            env.owner,
            f"batch-{number}.html",
            body=f"<p>Rule {number}</p>".encode(),
        )
        for number in range(2)
    ]
    member_item = uploaded(env.member_library, env.member, "member.html")
    snapshot = env.catalog.retrieval_snapshot()["documents"]
    assert len(snapshot) == 3

    registry_reads, html_reads = [], []
    resolve = env.catalog.ids.resolve_registered
    store = type(env.owner_store)
    get_html = store.get_library_html_documents

    def record_registry(identifiers):
        identifiers = list(identifiers)
        registry_reads.append(set(identifiers))
        return resolve(identifiers)

    def record_html(owner_store, identifiers):
        identifiers = list(identifiers)
        html_reads.append((owner_store.database.schema_prefix, set(identifiers)))
        return get_html(owner_store, identifiers)

    monkeypatch.setattr(env.catalog.ids, "resolve_registered", record_registry)
    monkeypatch.setattr(store, "get_library_html_documents", record_html)
    env.catalog.validate_retrieval_snapshot(snapshot)

    assert registry_reads == [{document["itemId"] for document in snapshot}]
    assert len(html_reads) == 2
    assert dict(html_reads) == {
        env.owner["storagePrefix"]: {item["htmlDocumentId"] for item in owner_items},
        env.member["storagePrefix"]: {member_item["htmlDocumentId"]},
    }

    with closing(env.member_database.connect("documents")) as db, db:
        db.execute("DELETE FROM library_files WHERE file_id=?", (member_item["htmlFileId"],))
    assert env.member_library.list_item(member_item["id"]) is not None
    with pytest.raises(ServiceError) as withdrawn:
        env.catalog.validate_retrieval_snapshot(snapshot)
    assert withdrawn.value.status == 409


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
