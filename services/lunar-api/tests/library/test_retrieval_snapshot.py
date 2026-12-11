"""The unified RAG snapshot follows current shared library publications only."""

from contextlib import closing

import pytest

from lunar_api.common.errors import ServiceError
from tests.library.test_shared_library import PDF, paired, public_id, uploaded
from tests.library.test_shared_library import environment as environment


def test_all_document_types_and_paired_files_enter_one_untruncated_snapshot(environment):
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
    group = paired(env.member_library, env.member)
    expected.add(public_id(env, env.member, group["id"]))
    private, _ = env.owner_store.save_file(
        "private.html", "text/html", b"<p>Private attachment</p>"
    )
    snapshot = env.catalog.retrieval_snapshot()
    assert {document["itemId"] for document in snapshot["documents"]} == expected
    assert len(snapshot["documents"]) == 44
    assert all(len(document["revision"]) == 64 for document in snapshot["documents"])
    assert private["id"] not in str(snapshot)
    assert "Private attachment" not in str(snapshot)
    assert snapshot["unreadable"] == []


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
    assert env.owner_store.file_path(first["sourceId"]).is_file()


def test_snapshot_rechecks_save_and_delete_and_removes_only_derived_rows(environment):
    env = environment
    group = paired(env.member_library, env.member)
    identifier = public_id(env, env.member, group["id"])
    snapshot = env.catalog.retrieval_snapshot()
    env.catalog.validate_retrieval_snapshot(snapshot["documents"])
    env.member_store.update_review_case_html(
        group["reviewCaseId"],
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
    env.member_library.delete_review(group["reviewCaseId"])
    with pytest.raises(ServiceError) as deleted:
        env.catalog.validate_retrieval_snapshot(refreshed["documents"])
    assert deleted.value.status == 409
    # Removing a review group intentionally retains its files in Data Bank.
    # Delete those remaining resources explicitly to exercise actual removal.
    for item in env.member_library.list(size=100)["items"]:
        env.member_library.delete(item["id"])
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
    item = uploaded(env.owner_library, env.owner, "withdrawn.html", kind="business")
    index = env.catalog.contract_index
    refresh = index._refresh

    def revoke_after_sources(db, sources, *, include_related=False):
        refresh(db, sources, include_related=include_related)
        with closing(env.database.connect("documents")) as documents, documents:
            documents.execute("DELETE FROM library_files WHERE file_id=?", (item["sourceId"],))

    monkeypatch.setattr(index, "_refresh", revoke_after_sources)
    with pytest.raises(ServiceError) as revoked:
        env.catalog.retrieval_snapshot()
    assert revoked.value.status == 409
    # Metadata is still listable, so this specifically exercises the fresh
    # publication check rather than relying on a deleted file or changed title.
    assert env.owner_library.list_item(item["id"]) is not None
    assert env.owner_store.file_path(item["sourceId"]).is_file()
