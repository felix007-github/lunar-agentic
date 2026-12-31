"""Shared documents use public IDs while application workloads remain owner-scoped."""

import asyncio
import hashlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Event, Lock
from types import SimpleNamespace
from uuid import uuid4

import pytest
from psycopg import Connection, sql

from lunar_api.common.company_aliases import CompanyAliases
from lunar_api.common.errors import ServiceError
from lunar_api.config import Settings
from lunar_api.repositories.auth.repository import AuthRepository
from lunar_api.repositories.library import contract_index
from lunar_api.repositories.library.contract_index import _search_key
from lunar_api.runtime.tenancy import user_settings
from lunar_api.services.library import preindex as preindex_service
from lunar_api.services.library import shared as shared
from lunar_api.services.library.preindex import LibraryPreindex, retrieval_document
from lunar_api.services.library.service import LibraryService
from lunar_api.services.library.shared import SharedLibraryCatalog
from lunar_api.storage.database import PostgresConnection, PostgresDatabase
from tests.database import Store, database_for
from tests.library.reference_fixtures import seed_snapshots

HTML = b"<p>Shared content in independent owner stores</p>"
PDF = b"%PDF-1.4 shared-library fixture"


def reference(text):
    return {
        "id": "SAME-SOURCE-ID",
        "title": "Reference source",
        "jurisdiction": "Test region",
        "year": 2026,
        "topic": "Test topic",
        "text": text,
        "synthetic": False,
    }


def public_id(env, user, local_id):
    return env.catalog.ids.ids_for(user["id"], [local_id])[local_id]


def uploaded(library, user, name="source.html", *, body=HTML, kind="law"):
    return library.upload([(name, "text/html", body)], kind, uploader=user)["items"][0]


def uploaded_pdf(library, user, name="source.pdf", *, kind="report"):
    return library.upload([(name, "application/pdf", PDF)], kind, uploader=user)["items"][0]


def reviewed(library, user, *, html_name="reviewed.html", body=HTML, kind="report"):
    return uploaded(library, user, html_name, body=body, kind=kind)


def expect_status(status, function, *args, **kwargs):
    with pytest.raises(ServiceError) as failure:
        function(*args, **kwargs)
    assert failure.value.status == status


@pytest.fixture
def environment(tmp_path_factory):
    # Leave room for user UUIDs and content hashes on Windows test paths.
    tmp_path = tmp_path_factory.mktemp("sl")
    database = database_for(tmp_path / "database")
    settings = Settings(data_dir=tmp_path / "platform", environ={}, env_file=None)
    auth = AuthRepository(database)
    users = []
    with auth.transaction() as db:
        for index, name in enumerate(("owner", "member", "idle")):
            user = {
                "id": uuid4().hex,
                "username": name,
                "displayName": name.title(),
                "role": "admin" if index == 0 else "member",
                "storagePrefix": database.schema_prefix
                if index == 0
                else "user_" + uuid4().hex[:24],
            }
            auth.create_user(
                db,
                user["id"],
                name,
                user["displayName"],
                "Unused controlled password hash",
                user["role"],
                user["storagePrefix"],
            )
            users.append(user)
    owner, member, idle = users
    member_settings = user_settings(settings, database, member)
    member_database = PostgresDatabase(database.dsn, member["storagePrefix"], max_size=2)
    owner_store = Store(settings.paths["documents"], database=database)
    member_store = Store(member_settings.paths["documents"], database=member_database)
    owner_library = LibraryService(owner_store)
    member_library = LibraryService(member_store)
    catalog = SharedLibraryCatalog(settings, database)
    try:
        yield SimpleNamespace(
            database=database,
            settings=settings,
            auth=auth,
            owner=owner,
            member=member,
            idle=idle,
            owner_store=owner_store,
            member_store=member_store,
            member_database=member_database,
            owner_library=owner_library,
            member_library=member_library,
            catalog=catalog,
        )
    finally:
        catalog.close()
        member_database.close()


def test_commit_preindexes_the_same_current_version_as_qa_and_excludes_private_html(environment):
    env = environment

    async def scenario():
        calls = asyncio.Queue()

        class Client:
            async def call(self, operation, payload, *, enforce_request_limit):
                assert operation == "search.library_preindex" and enforce_request_limit
                await calls.put(payload)
                return {"status": "ready"}

        preindex = env.catalog.preindex = LibraryPreindex(env.catalog, Client())
        view = env.catalog.for_user(env.member, env.member_library)
        async with preindex.lifespan():
            raw, _ = env.member_store.save_file("private.html", "text/html", b"<p>Private body</p>")
            private = env.member_store.create_html_document(raw["id"])
            env.catalog.record_change(env.member["id"], [f"html:{private['id']}"])
            item = uploaded(view, env.member)
            first = await asyncio.wait_for(calls.get(), 10)
            updated = view.detail(item["id"])["item"]
            local_id = env.catalog.resolve_identity(item["id"])[1]
            env.member_store.update_html_document(
                local_id.split(":")[1],
                "<p>New published text</p>",
                expected_version=updated["htmlVersion"],
            )
            env.catalog.record_change(env.member["id"], [local_id])
            latest = await asyncio.wait_for(calls.get(), 10)
            qa = env.catalog.retrieval_snapshot(f"资料 ID：{item['id']} 的内容")
            assert first["documents"][0]["itemId"] == item["id"]
            assert first["documents"][0]["revision"] != latest["documents"][0]["revision"]
            assert latest["scope"] == latest["libraryScope"] == qa["library_scope"]
            assert latest["documents"] == [retrieval_document(qa["documents"][0])]

    asyncio.run(scenario())


def test_preindex_old_acknowledgement_cannot_remove_a_new_save(environment):
    env = environment
    preindex = LibraryPreindex(env.catalog, None)
    preindex._initialize()
    owner_id, local_id = env.owner["id"], "html:fixture"
    preindex._enqueue(owner_id, [local_id, local_id])
    original = preindex._claim()
    assert original[:2] == (owner_id, local_id) and preindex._claim() is None

    preindex._enqueue(owner_id, [local_id])
    preindex._finish(original, None)
    current = preindex._claim()
    assert current[:2] == original[:2] and current[2] != original[2]
    preindex._finish(current, preindex_service._Progress("ready", 20 * 60))
    assert preindex._claim() is None

    restarted = LibraryPreindex(env.catalog, None)
    restarted._initialize()
    pending = restarted._claim()
    assert pending[:2] == current[:2]
    restarted._finish(pending, None)
    assert restarted._claim() is None


def test_index_status_and_retry_follow_current_published_revision(environment, monkeypatch):
    env = environment
    monkeypatch.setattr(preindex_service, "_RECHECK", 0)
    monkeypatch.setattr(preindex_service, "_RETRY_COOLDOWN", 0)

    async def scenario():
        replies = iter(("building", "failed", "ready"))

        class Client:
            async def call(self, _operation, _payload, **_options):
                return {"status": next(replies)}

        worker = env.catalog.preindex = LibraryPreindex(env.catalog, Client())
        worker._initialize()
        worker.loop = asyncio.get_running_loop()
        worker.wake = asyncio.Event()
        owner = env.catalog.for_user(env.owner, env.owner_library)
        member = env.catalog.for_user(env.member, env.member_library)
        legacy = uploaded(env.owner_library, env.owner)
        item_id = public_id(env, env.owner, legacy["id"])
        assert member.index_statuses([item_id, "0" * 12]) == {item_id: "queued"}

        async def advance():
            job = worker._claim()
            assert job is not None
            worker._finish(job, await worker._dispatch(*job[:2]))

        await advance()
        assert owner.index_statuses([item_id]) == {item_id: "building"}
        await advance()
        assert member.index_statuses([item_id]) == {item_id: "failed"}
        expect_status(403, member.retry_index, item_id)
        owner.retry_index(item_id)
        assert owner.index_statuses([item_id]) == {item_id: "queued"}
        expect_status(409, owner.retry_index, item_id)
        await advance()
        assert owner.index_statuses([item_id]) == {item_id: "ready"}

        # An update that missed the notification still cannot show an older version as ready.
        env.owner_store.update_html_document(
            legacy["htmlDocumentId"], "<p>New body</p>", expected_version=legacy["htmlVersion"]
        )
        assert member.index_statuses([item_id]) == {item_id: "queued"}
        stale_job = worker._claim()
        worker._finish(stale_job, None)

        pdf = uploaded_pdf(owner, env.owner)
        await advance()
        assert owner.index_statuses([pdf["id"]]) == {pdf["id"]: "no-text"}
        expect_status(409, owner.retry_index, pdf["id"])
        assert worker._claim() is None

    asyncio.run(scenario())


def test_index_status_reads_each_owner_before_opening_another_owner_pool():
    resolved = {
        "a" * 12: ("owner-a", "html:first"),
        "b" * 12: ("owner-b", "html:second"),
        "c" * 12: ("owner-a", "html:third"),
    }
    opens = []
    current_pool = None

    def owner_library(owner_id):
        nonlocal current_pool
        opens.append(owner_id)
        pool = current_pool = object()

        def list_item(local_id, *, published_only=False):
            assert pool is current_pool, "Opening another owner evicted this pool"
            assert published_only
            return {"id": local_id, "revision": "revision:" + local_id}

        return SimpleNamespace(list_item=list_item)

    def statuses(versions):
        assert versions == {key: "revision:" + key[1] for key in resolved.values()}
        return {key: "ready" for key in versions}

    catalog = SimpleNamespace(
        ids=SimpleNamespace(resolve_many=lambda _ids: resolved),
        contract_index=SimpleNamespace(preindex_revision=lambda item: item["revision"]),
        preindex=SimpleNamespace(statuses=statuses),
        _owner_library=owner_library,
    )
    view = shared.SharedLibraryView(catalog, {"id": "viewer"}, None)

    assert view.index_statuses(list(resolved)) == dict.fromkeys(resolved, "ready")
    assert opens == ["owner-a", "owner-b"]


def test_same_file_hash_and_reference_id_keep_each_owners_names_metadata_and_content(environment):
    env = environment
    left = uploaded(env.owner_library, env.owner, "owner.html", kind="law")
    right = uploaded(env.member_library, env.member, "member.html", kind="contract")
    assert left["htmlFileId"] == right["htmlFileId"] and left["id"] != right["id"]
    env.owner_library.rename(left["id"], "Owner's law")
    env.member_library.rename(right["id"], "Member's contract")
    seed_snapshots(env.owner_library, [reference("Owner reference body")])
    seed_snapshots(env.member_library, [reference("Member reference body")])
    view = env.catalog.for_user(env.member, env.member_library)
    result = view.list(size=100)
    assert result["total"] == 4 and result["counts"] == {"file": 2, "reference": 2}
    assert len({item["id"] for item in result["items"]}) == 4
    for user, item, title, kind in (
        (env.owner, left, "Owner's law", "law"),
        (env.member, right, "Member's contract", "contract"),
    ):
        identifier = public_id(env, user, item["id"])
        detail = view.detail(identifier)
        assert detail["content"] == HTML.decode()
        assert detail["item"]["id"] == identifier and len(identifier) == 12
        assert not {"ownerId", "localId", "source", "sourceId"} & detail["item"].keys()
        assert detail["item"]["title"] == title
        assert detail["item"]["documentType"] == kind
        assert detail["item"]["uploaderName"] == user["displayName"]
    references = [item for item in result["items"] if item["fileType"] == "text/plain"]
    assert len({env.catalog.ids.resolve(item["id"])[1] for item in references}) == 1
    assert {
        env.catalog.ids.resolve(item["id"])[0]: view.resolve(item["id"])[1] for item in references
    } == {
        env.owner["id"]: b"Owner reference body",
        env.member["id"]: b"Member reference body",
    }


def test_contract_index_searches_literal_parties_and_refreshes_saved_revisions(environment):
    env = environment
    company = "lunar科技公司"
    counterparty = "拾光数字工坊"
    original = (
        "<h1>甲乙双方</h1><p>甲方为ＬＵＮＡＲ 科技公司，乙方为拾光<br>数字工坊。</p>"
        "<h2>第四条 付款</h2><p>服务费 80 元。</p>"
    )
    uploaded(env.owner_library, env.owner, body=original.encode(), kind="law")
    uploaded(
        env.owner_library,
        env.owner,
        body=f"<p>乙方为{counterparty}。</p>".encode(),
        kind="contract",
    )
    group = reviewed(env.member_library, env.member, body=original.encode(), kind="contract")
    item_id = public_id(env, env.member, group["id"])
    (match,) = env.catalog.search_contracts(counterparty, company)
    assert match["itemId"] == item_id
    assert {"text": "服务费 80 元。", "section": "第四条 付款"}.items() <= match["blocks"][
        -1
    ].items()
    assert env.catalog.search_contracts("拾光%", company) == []
    with closing(env.database.connect("search")) as db:
        indexdef = db.execute(
            "SELECT indexdef FROM pg_indexes WHERE schemaname=current_schema() "
            "AND indexname='data_bank_contracts_body_trgm'"
        ).fetchone()[0]
        db.execute("SET LOCAL enable_seqscan=off")
        plan = db.execute(
            "EXPLAIN SELECT local_id FROM data_bank_contracts WHERE body LIKE ?",
            (f"%{_search_key(counterparty)}%",),
        ).fetchall()
    assert "USING gin" in indexdef and "gin_trgm_ops" in indexdef
    assert any("Bitmap Index Scan on data_bank_contracts_body_trgm" in line for (line,) in plan)

    revised = original.replace("拾光<br>数字工坊", "青禾数据工坊").replace("80 元", "90 元")
    env.member_store.update_html_document(
        group["htmlDocumentId"], revised, expected_version=group["htmlVersion"]
    )
    assert env.catalog.search_contracts(counterparty, company) == []
    (updated,) = env.catalog.search_contracts("青禾数据工坊", company)
    assert updated["itemId"] == item_id
    assert updated["blocks"][-1]["text"] == "服务费 90 元。"

    env.member_library.delete(group["id"])
    assert all(
        hit["itemId"] != item_id for hit in env.catalog.search_contracts("青禾数据工坊", company)
    )
    with closing(env.database.connect("search")) as db:
        assert (
            db.execute(
                "SELECT 1 FROM data_bank_contracts WHERE owner_id=? AND local_id=?",
                (env.member["id"], group["id"]),
            ).fetchone()
            is None
        )


def test_related_search_covers_all_published_types_and_keeps_bilateral_scope(
    environment, monkeypatch
):
    env = environment
    name = "栖原软件工作室"
    alias = "栖原工作室"
    company = "lunar科技公司"
    env.settings.data_bank_company_aliases = CompanyAliases({name: [alias]})
    contract = uploaded(
        env.owner_library,
        env.owner,
        "项目合同.html",
        body=f"<h1>服务协议</h1><p>甲方为{company}，乙方为{name}。</p>".encode(),
        kind="contract",
    )
    case_pdf = uploaded_pdf(env.member_library, env.member, f"{name}案例.pdf", kind="case")
    case = reviewed(
        env.member_library,
        env.member,
        html_name="判例正文.html",
        body=f"<p>法院核对{company}与{alias}的交付。</p>".encode(),
        kind="case",
    )
    pdf = env.owner_library.upload(
        [(f"{alias}报告.pdf", "application/pdf", PDF + b" title-only")],
        "report",
        uploader=env.owner,
    )["items"][0]
    env.owner_library.upload(
        [("正文未经提取.pdf", "application/pdf", PDF + name.encode())],
        "report",
        uploader=env.owner,
    )
    seed_snapshots(env.owner_library, [reference(f"事先调查包括{name}的公开活动。")])
    ref = next(item for item in env.owner_library.list()["items"] if item["source"] == "reference")

    result = env.catalog.search_related(name)
    hits = {item["itemId"]: item for item in result["items"]}
    contract_id = public_id(env, env.owner, contract["id"])
    case_id = public_id(env, env.member, case["id"])
    case_pdf_id = public_id(env, env.member, case_pdf["id"])
    pdf_id = public_id(env, env.owner, pdf["id"])
    reference_id = public_id(env, env.owner, ref["id"])
    assert set(hits) == {contract_id, case_id, case_pdf_id, pdf_id, reference_id}
    assert result["total"] == 5
    assert hits[contract_id]["matchedBlock"] == 1
    assert hits[case_id]["documentType"] == "case"
    assert hits[case_id]["matchedTerm"] == alias
    assert {
        "title",
        "itemId",
        "blocks",
        "matchedBlock",
        "documentType",
        "revision",
        "pdfVersion",
    } == hits[pdf_id].keys()
    assert hits[pdf_id]["matchedBlock"] is None and hits[pdf_id]["blocks"] == []
    assert hits[case_pdf_id]["matchedBlock"] is None and hits[case_pdf_id]["blocks"] == []
    assert name in hits[reference_id]["blocks"][0]["text"]
    assert env.catalog.search_related("栖原%") == {"items": [], "total": 0}
    assert [item["itemId"] for item in env.catalog.search_contracts(name, company)] == [contract_id]

    env.member_store.update_html_document(
        case["htmlDocumentId"],
        "<p>澄明设计事务所的交付。</p>",
        expected_version=case["htmlVersion"],
    )
    (updated,) = env.catalog.search_related("澄明设计事务所")["items"]
    assert updated["itemId"] == case_id
    assert updated["matchedBlock"] == 0
    env.member_library.rename(case["id"], "已更名的案例文书")
    (renamed,) = env.catalog.search_related("已更名的案例文书")["items"]
    assert renamed["itemId"] == case_id
    assert renamed["matchedBlock"] is None
    env.owner_library.delete(pdf["id"])
    monkeypatch.setattr(contract_index, "_MAX_RELATED", 1)
    limited = env.catalog.search_related(alias)
    # The PDF filename matches its own independent row after renaming the HTML.
    assert limited["total"] == 3
    assert len(limited["items"]) == 1


def test_startup_keeps_legacy_file_public_id_for_a_foreign_html_document(environment):
    env = environment
    file, _ = env.member_store.save_file("legacy.html", "text/html", HTML)
    identifier = public_id(env, env.member, "file:" + file["id"])
    missing_html = b"<p>A file that had already been removed at migration time.</p>"
    missing_id = public_id(env, env.member, "file:" + hashlib.sha256(missing_html).hexdigest())
    idle_paths = user_settings(env.settings, env.database, env.idle).paths
    env.catalog.migrate_existing_documents()
    view = env.catalog.for_user(env.owner, env.owner_library)
    detail = view.detail(identifier)
    assert detail["item"]["id"] == identifier
    assert len(detail["item"]["htmlVersion"]) == 32
    assert detail["item"]["fileType"] == "text/html"
    assert {"files", "htmlFileId", "htmlDocumentId"}.isdisjoint(detail["item"])
    assert detail["content"] == HTML.decode()
    renamed = view.rename(identifier, "Named during foreign access")
    assert renamed["id"] == identifier
    assert renamed["lastModifiedBy"] == env.owner["username"]
    view.delete(identifier)
    replacement = uploaded(env.member_library, env.member, "legacy.html")
    uploaded(env.member_library, env.member, "missing.html", body=missing_html)
    env.catalog.migrate_existing_documents()
    expect_status(404, view.detail, identifier)
    expect_status(404, view.detail, missing_id)
    assert public_id(env, env.member, replacement["id"]) != identifier
    assert not any(path.exists() for path in idle_paths.values())
    with closing(env.database.existing_connection("auth")) as db:
        assert (
            db.execute(
                "SELECT to_regclass(?)", (env.idle["storagePrefix"] + "_documents.files",)
            ).fetchone()[0]
            is None
        )


def test_original_public_alias_can_still_select_the_current_html_in_rag(environment):
    env = environment
    item = uploaded(env.member_library, env.member, kind="contract")
    canonical = public_id(env, env.member, item["id"])
    alias = public_id(env, env.member, "file:" + item["htmlFileId"])
    with closing(env.member_database.connect("documents")) as connection, connection:
        connection.execute(
            "INSERT INTO html_document_file_aliases(original_file_id,document_id) VALUES(?,?)",
            (item["htmlFileId"], item["htmlDocumentId"]),
        )
    env.catalog.migrate_existing_documents()
    view = env.catalog.for_user(env.owner, env.owner_library)
    assert view.detail(alias)["item"]["id"] == canonical
    assert view.list(item_id=alias)["items"][0]["id"] == canonical
    env.member_store.update_html_document(
        item["htmlDocumentId"],
        "<p>Latest contract clause.</p>",
        expected_version=item["htmlVersion"],
    )
    snapshot = env.catalog.retrieval_snapshot(f"资料 ID：{alias} 的条款")
    (document,) = snapshot["documents"]
    assert document["itemId"] == canonical
    assert document["blocks"][0]["text"] == "Latest contract clause."
    env.catalog.validate_retrieval_snapshot([{**document, "itemId": alias}])
    view.delete(canonical)
    uploaded(env.member_library, env.member, kind="contract")
    env.catalog.migrate_existing_documents()
    expect_status(404, view.detail, alias)


def test_legacy_identifiers_are_rejected_even_for_the_owner(environment):
    env = environment
    owner_only = uploaded(env.owner_library, env.owner)
    view = env.catalog.for_user(env.member, env.member_library)
    expect_status(404, view.detail, owner_only["id"])
    expect_status(404, view.resolve, owner_only["id"])
    assert view.detail(public_id(env, env.owner, owner_only["id"]))["content"] == HTML.decode()
    own = uploaded(env.member_library, env.member)
    assert own["htmlFileId"] == owner_only["htmlFileId"]
    expect_status(404, view.detail, own["id"])
    expect_status(404, view.detail, f"shared:{env.member['id']}:{own['id']}")
    assert view.detail(public_id(env, env.member, own["id"]))["item"]["canRename"]


def test_admin_opens_sharing_without_promoting_the_html_or_seeing_private_id(environment):
    env = environment
    item = uploaded(env.member_library, env.member)
    identifier = public_id(env, env.member, item["id"])
    member = env.catalog.for_user(env.member, env.member_library)
    admin = env.catalog.for_user(env.owner, env.owner_library)
    assert member.detail(identifier)["item"]["canOpenPrivateWorkspace"]
    assert member.detail(identifier)["item"]["htmlDocumentId"] == item["htmlDocumentId"]
    detail = admin.detail(identifier)
    assert detail["content"] == HTML.decode()
    assert detail["item"]["canEdit"]
    assert not detail["item"]["canOpenPrivateWorkspace"]
    assert "htmlDocumentId" not in detail["item"]
    assert env.owner_store.list_html_documents()[1] == 0
    assert env.member_store.list_html_documents()[1] == 1


def test_pdf_and_html_have_separate_rows_and_keep_actor_permissions(environment):
    env = environment
    group = reviewed(env.owner_library, env.owner)
    pdf = uploaded_pdf(env.owner_library, env.owner)
    pdf_id = public_id(env, env.owner, pdf["id"])
    foreign = env.catalog.for_user(env.member, env.member_library)
    identifier = public_id(env, env.owner, group["id"])
    detail = foreign.detail(identifier)["item"]
    assert detail["id"] == identifier and "htmlDocumentId" not in detail
    assert not any(
        detail[key]
        for key in (
            "canRename",
            "canDelete",
            "canEdit",
            "canOpenPrivateWorkspace",
        )
    )
    assert {"files", "htmlFileId"}.isdisjoint(detail)
    item, content = foreign.resolve(pdf_id)
    assert item["id"] == pdf_id and content == PDF
    owner_view = env.catalog.for_user(env.owner, env.owner_library)
    assert "htmlDocumentId" not in owner_view.list(item_id=identifier)["items"][0]
    own = owner_view.detail(identifier)["item"]
    assert own["htmlDocumentId"] == group["htmlDocumentId"]
    assert all(own[key] for key in ("canRename", "canEdit", "canOpenPrivateWorkspace"))
    assert "canDeleteReview" not in own
    assert own["canDelete"] is True
    listed = {item["fileType"]: item for item in owner_view.list()["items"]}
    assert set(listed) == {"application/pdf", "text/html"}
    assert listed["application/pdf"]["id"] == pdf_id
    assert listed["application/pdf"]["canDelete"] is True
    assert foreign.list(item_id=pdf_id)["items"][0]["canDelete"] is False
    assert listed["text/html"]["id"] == identifier
    assert listed["text/html"]["canDelete"] is True
    assert all("files" not in item for item in listed.values())
    env.owner_library.rename(group["id"], "Renamed group")
    downloaded, content = foreign.resolve(identifier, for_download=True)
    assert content == HTML and downloaded["fileType"] == "text/html"
    assert downloaded["filename"] == "Renamed group.html"


def test_html_name_and_title_follow_the_document_across_shared_content_edits(environment):
    env = environment
    owner = env.catalog.for_user(env.owner, env.owner_library)
    reader = env.catalog.for_user(env.member, env.member_library)
    first = uploaded(env.owner_library, env.owner, "alpha.htm", body=b"<p>Original</p>")
    second = uploaded(env.owner_library, env.owner, "beta.html")
    alpha = public_id(env, env.owner, first["id"])
    beta = public_id(env, env.owner, second["id"])
    alias = public_id(env, env.owner, "file:" + first["htmlFileId"])
    env.catalog.migrate_existing_documents()
    saved = owner.update_html(alpha, HTML.decode(), expected_version=first["htmlVersion"])["item"]
    assert saved["title"] == saved["filename"] == "alpha.htm"
    assert env.owner_library.list_item(first["id"])["htmlFileId"] == second["htmlFileId"]
    assert reader.detail(alias)["item"]["filename"] == "alpha.htm"
    assert {item["id"]: item["filename"] for item in reader.list()["items"]} == {
        alpha: "alpha.htm",
        beta: "beta.html",
    }
    assert [item["id"] for item in reader.list(title="alpha")["items"]] == [alpha]
    assert reader.list(item_id=alpha, title="beta")["total"] == 0
    expect_status(403, reader.rename, alias, "Not allowed")
    owner.rename(alpha, "New title")
    for name, identifier in (("alpha.htm", alpha), ("New title", alpha), ("beta.html", beta)):
        snapshot = env.catalog.retrieval_snapshot(f"请概括《{name}》")
        assert [doc["itemId"] for doc in snapshot["documents"]] == [identifier]
        env.catalog.validate_retrieval_snapshot(snapshot["documents"])
    download, content = reader.resolve(alias, for_download=True)
    assert download["filename"] == "New title.htm" and content == HTML
    updated = owner.update_html(alpha, "<p>Diverged</p>", expected_version=saved["htmlVersion"])
    assert updated["item"]["filename"] == "alpha.htm"
    assert reader.detail(beta)["item"]["filename"] == "beta.html"
    assert reader.resolve(beta, for_download=True)[1] == HTML


def test_other_members_can_read_but_cannot_rename_or_delete_foreign_material(environment):
    env = environment
    item = uploaded(env.owner_library, env.owner, body=b"<p>Owner standalone</p>")
    group = reviewed(env.owner_library, env.owner)
    view = env.catalog.for_user(env.member, env.member_library)
    expect_status(403, view.rename, public_id(env, env.owner, item["id"]), "Forbidden change")
    expect_status(403, view.delete, public_id(env, env.owner, item["id"]))
    pdf = uploaded_pdf(env.owner_library, env.owner)
    expect_status(403, view.delete, public_id(env, env.owner, pdf["id"]))
    expect_status(403, view.delete, public_id(env, env.owner, group["id"]))
    expect_status(
        403,
        view.update_html,
        public_id(env, env.owner, group["id"]),
        "<p>Forbidden</p>",
        expected_version=group["htmlVersion"],
    )
    expect_status(404, view.delete, public_id(env, env.owner, "file:" + "f" * 64))
    assert env.owner_library.detail(item["id"])["item"]["title"] == "source.html"
    assert env.owner_store.get_html_document(group["htmlDocumentId"])


def test_admin_management_grants_shared_editing_but_not_private_workspace_access(environment):
    env = environment
    left = uploaded(env.owner_library, env.owner)
    right = uploaded(env.member_library, env.member)
    admin = env.catalog.for_user(env.owner, env.owner_library)
    foreign_id = public_id(env, env.member, right["id"])
    detail = admin.detail(foreign_id)["item"]
    assert detail["canRename"] and detail["canDelete"]
    assert detail["canEdit"] and not detail["canOpenPrivateWorkspace"]
    renamed = admin.rename(foreign_id, "Admin changed only the member copy")
    assert renamed["id"] == foreign_id
    assert env.owner_library.detail(left["id"])["item"]["title"] == "source.html"
    admin.delete(foreign_id)
    expect_status(404, env.member_library.detail, right["id"])
    assert env.owner_library.resolve(left["id"])[1] == HTML
    group = reviewed(env.member_library, env.member)
    review_id = public_id(env, env.member, group["id"])
    permissions = admin.detail(review_id)["item"]
    assert permissions["canRename"] and permissions["canDelete"]
    assert permissions["canEdit"] and not permissions["canOpenPrivateWorkspace"]
    admin.delete(review_id)
    expect_status(404, admin.detail, review_id)
    assert env.member_store.list_files() == []


def test_batch_html_metadata_reads_owner_local_items_and_retention(environment, monkeypatch):
    env = environment
    published = uploaded(env.member_library, env.member)
    foreign = uploaded(env.owner_library, env.owner, body=b"<p>Foreign fixture.</p>")
    raw, _ = env.member_store.save_file("private.html", "text/html", b"<p>Private fixture.</p>")
    document = env.member_store.create_html_document(raw["id"])
    private_id = "html:" + document["id"]
    private = env.member_library.list_item(private_id)
    execute = Connection.execute
    statements = []

    def record(connection, statement, *args, **kwargs):
        statements.append(
            statement.as_string(connection) if isinstance(statement, sql.Composable) else statement
        )
        return execute(connection, statement, *args, **kwargs)

    with monkeypatch.context() as context:
        context.setattr(Connection, "execute", record)
        identifiers = [published["id"], private_id, foreign["id"], published["id"]]
        assert env.member_library.list_html_items(identifiers) == {
            published["id"]: (published, True),
            private_id: (private, False),
        }
        assert len(statements) == 1

        file_ids = [published["htmlFileId"], raw["id"], foreign["htmlFileId"]]
        assert env.member_store.retained_file_ids(file_ids) == {published["htmlFileId"]}
        assert len(statements) == 2
        owner_schema = env.member_store.database.schema_name("documents")
        assert f'"{owner_schema}"."html_documents"' in statements[0]
        assert f'"{owner_schema}"."library_files"' in statements[1]

        assert env.member_library.list_html_items([]) == {}
        assert env.member_store.retained_file_ids([]) == set()
        assert len(statements) == 2


def test_unpublished_html_blob_does_not_have_a_separate_resource_lifecycle(environment):
    env = environment
    group = reviewed(env.member_library, env.member)
    view = env.catalog.for_user(env.member, env.member_library)
    blob = public_id(env, env.member, "file:" + group["htmlFileId"])
    expect_status(404, view.detail, blob)
    expect_status(404, view.rename, blob, "Alias rename")
    expect_status(404, view.delete, blob)


def test_reviewed_html_deletion_requires_the_public_item_id(environment):
    env = environment
    group = reviewed(env.member_library, env.member)
    identifier = public_id(env, env.member, group["id"])
    view = env.catalog.for_user(env.member, env.member_library)
    for legacy in (
        group["id"],
        group["htmlDocumentId"],
        f"shared:{env.member['id']}:{group['id']}",
    ):
        expect_status(404, view.delete, legacy)
    view.delete(identifier)
    expect_status(404, view.detail, identifier)
    assert env.member_store.list_files() == []


def test_global_filters_counts_and_pages_are_applied_after_collecting_all_owners(environment):
    env = environment
    uploaded(env.owner_library, env.owner, "Policy Alpha.html", kind="law")
    uploaded(env.member_library, env.member, "Policy Beta.html", kind="report")
    seed_snapshots(env.owner_library, [reference("Reference body")])
    view = env.catalog.for_user(env.member, env.member_library)
    result = view.list(size=100)
    assert result["counts"] == {"file": 2, "reference": 1} and result["total"] == 3
    assert result["uploaderNames"] == ["Member", "Owner", "原始文档"]
    pages = [view.list(page=page, size=1) for page in (1, 2, 3, 4)]
    assert all(page["total"] == 3 and page["counts"] == result["counts"] for page in pages)
    assert {page["items"][0]["id"] for page in pages[:3]} == {
        item["id"] for item in result["items"]
    }
    assert pages[3]["items"] == []
    selected = view.list(
        title="Policy", document_type=["law", "report"], intake_source=["manual_upload"]
    )
    assert selected["total"] == 2
    assert view.list(title="Beta", document_type=["law"])["total"] == 0
    assert view.list(document_type=["report"])["items"][0]["uploaderName"] == "Member"
    owner_filter = {
        "uploader": " wNe ",
        "title": "Policy",
        "document_type": ["law", "report"],
        "intake_source": ["manual_upload"],
        "size": 1,
    }
    owner_page = view.list(**owner_filter)
    assert owner_page["total"] == 1 and owner_page["counts"] == result["counts"]
    assert owner_page["items"][0]["uploaderName"] == "Owner"
    assert owner_page["items"][0]["canRename"] is False
    assert view.list(**owner_filter, page=2)["items"] == []
    exact = view.list(title="Policy", uploader_name="Owner", size=1)
    assert exact["items"] == owner_page["items"] and exact["total"] == 1
    assert exact["uploaderNames"] == result["uploaderNames"]
    no_matches = view.list(title="Beta", uploader_name="Owner")
    assert no_matches["total"] == 0 and no_matches["uploaderNames"] == result["uploaderNames"]
    matched_owners = [
        view.list(
            title="Policy", uploader_name=[" Owner ", "Member", "Member", " "], size=1, page=page
        )
        for page in (1, 2)
    ]
    assert all(
        page["total"] == 2 and page["uploaderNames"] == result["uploaderNames"]
        for page in matched_owners
    )
    assert {page["items"][0]["uploaderName"] for page in matched_owners} == {"Owner", "Member"}


def test_list_started_during_a_delete_commit_cannot_restore_the_deleted_item(environment):
    env = environment
    items = [{"id": "deleted-document"}]
    committing, scanned = Event(), Event()
    finish_commit, finish_scan = Event(), Event()

    class DelayedCommit:
        def commit(self):
            committing.set()
            assert finish_commit.wait(5)
            items.clear()

    def list_items(**_):
        snapshot = list(items)
        scanned.set()
        assert finish_scan.wait(5)
        return {"items": snapshot}

    connection = PostgresConnection(env.database, DelayedCommit(), "documents", False)
    connection.dirty = True
    library = SimpleNamespace(database=env.database, list=list_items)

    def delete():
        connection.commit()
        env.catalog.invalidate(env.owner["id"])

    with ThreadPoolExecutor(max_workers=2) as executor:
        deletion = executor.submit(delete)
        try:
            assert committing.wait(5)
            listing = executor.submit(env.catalog._items_for, env.owner, library)
            assert scanned.wait(5)
            finish_commit.set()
            deletion.result(timeout=5)
        finally:
            finish_commit.set()
            finish_scan.set()
        assert listing.result(timeout=5) == [{"id": "deleted-document"}]

    assert env.catalog._items_for(env.owner, library) == []


def test_exact_id_resolves_one_owner_and_preserves_shared_listing_permissions(
    environment, monkeypatch
):
    env = environment
    group = reviewed(env.owner_library, env.owner)
    pdf = uploaded_pdf(env.owner_library, env.owner)
    uploaded(env.member_library, env.member)
    view = env.catalog.for_user(env.member, env.member_library)
    identifier = public_id(env, env.owner, group["id"])
    listed = {item["id"]: item for item in view.list()["items"]}
    expected = listed[identifier]
    pdf_identifier = public_id(env, env.owner, pdf["id"])
    raw_html = public_id(env, env.owner, "file:" + group["htmlFileId"])
    owners = env.catalog._owners
    checked = []

    def targeted_owners(owner_id=None):
        assert owner_id == env.owner["id"]
        checked.append(owner_id)
        return owners(owner_id)

    def forbidden(*_args, **_kwargs):
        pytest.fail("Exact shared ID lookup must not enumerate libraries or read document files")

    monkeypatch.setattr(env.catalog, "_owners", targeted_owners)
    for name in ("list", "list_catalog", "resolve"):
        monkeypatch.setattr(LibraryService, name, forbidden)
    for name in ("list_files", "list_html_documents", "file_path"):
        monkeypatch.setattr(type(env.owner_store), name, forbidden)

    exact = view.list(item_id=f"  {identifier}  ", size=1, document_type=["report"])
    assert exact["total"] == 1 and exact["items"] == [expected]
    assert exact["counts"] == {"file": 1, "reference": 0}
    assert "uploaderNames" not in exact
    assert checked == [env.owner["id"]]
    assert view.list(item_id=group["id"])["items"] == []
    assert view.list(item_id=identifier[:-1])["items"] == []
    assert checked == [env.owner["id"]]
    assert view.list(item_id=pdf_identifier)["items"] == [listed[pdf_identifier]]
    assert view.list(item_id=raw_html)["items"] == []
    missing = view.list(item_id="f" * 12)
    assert missing["total"] == 0 and missing["counts"] == {"file": 0, "reference": 0}
    assert checked == [env.owner["id"]] * 3


def test_disabled_owners_resources_remain_visible_and_empty_owners_create_no_storage(environment):
    env = environment
    item = uploaded(env.owner_library, env.owner)
    with env.auth.transaction() as db:
        db.execute("UPDATE users SET disabled=TRUE WHERE id=?", (env.owner["id"],))
    view = env.catalog.for_user(env.member, env.member_library)
    assert view.list()["items"][0]["id"] == public_id(env, env.owner, item["id"])
    idle_settings = user_settings(env.settings, env.database, env.idle)
    assert not idle_settings.data_dir.exists()
    assert env.idle["id"] not in env.catalog._libraries
    with closing(env.database.existing_connection("auth")) as db:
        assert (
            db.execute(
                "SELECT to_regnamespace(?)", (env.idle["storagePrefix"] + "_documents",)
            ).fetchone()[0]
            is None
        )


def test_shared_reads_do_not_initialize_private_modules_or_modify_their_task_state(environment):
    env = environment
    uploaded(env.member_library, env.member)
    for module in ("search", "studio", "citations"):
        with closing(env.member_database.connect(module)) as db, db:
            db.executescript("CREATE TABLE lifecycle_probe (state TEXT NOT NULL)")
            db.execute("INSERT INTO lifecycle_probe VALUES (?)", ("running",))
    env.catalog.for_user(env.owner, env.owner_library).list()
    for module in ("search", "studio", "citations"):
        with closing(env.member_database.existing_connection(module)) as db:
            assert db.execute("SELECT state FROM lifecycle_probe").fetchall() == [("running",)]
            assert db.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema=current_schema()"
            ).fetchall() == [("lifecycle_probe",)]


def test_registry_reads_never_select_auth_credentials_and_reject_untrusted_owner_ids(
    environment, monkeypatch
):
    env = environment
    item = uploaded(env.owner_library, env.owner)
    original = env.database.existing_connection
    statements = []

    def observed(*args, **kwargs):
        db = original(*args, **kwargs)
        execute = db.execute

        def record(statement, parameters=None):
            statements.append(statement)
            return execute(statement, parameters)

        db.execute = record
        return db

    monkeypatch.setattr(env.database, "existing_connection", observed)
    view = env.catalog.for_user(env.member, env.member_library)
    view.list()
    view.detail(public_id(env, env.owner, item["id"]))
    assert not any(
        "password" in value.lower() or "select * from users" in value.lower()
        for value in statements
    )
    for identifier in (
        "shared:../../private:file:" + "f" * 64,
        "shared:" + "f" * 32 + ":" + item["id"],
        public_id(env, env.idle, item["id"]),
    ):
        expect_status(404, view.detail, identifier)


def test_storage_root_mismatch_fails_closed_without_caching_a_foreign_library(environment):
    env = environment
    wrong = Settings(data_dir=env.settings.data_dir / "wrong-root", environ={}, env_file=None)
    catalog = SharedLibraryCatalog(wrong, env.database)
    try:
        owner = catalog._owners(env.member["id"])[0]
        with pytest.raises(ValueError, match="directory"):
            catalog._library_for(owner, published_only=True)
        uploaded(env.member_library, env.member)
        with pytest.raises(ValueError, match="directory"):
            catalog._owner_library(env.member["id"])
        assert env.member["id"] not in catalog._libraries
    finally:
        catalog.close()


def test_pool_cache_has_small_foreign_pools_closes_only_owned_resources_and_never_reopens(
    environment, monkeypatch
):
    env = environment
    uploaded(env.member_library, env.member)
    created = []

    def factory(*args, **kwargs):
        assert kwargs["max_size"] == 2
        database = PostgresDatabase(*args, **kwargs)
        created.append(database)
        return database

    monkeypatch.setattr(shared, "PostgresDatabase", factory)
    view = env.catalog.for_user(env.owner, env.owner_library)
    view.list()
    view.list()
    assert len(created) == 1
    env.catalog.close()
    env.catalog.close()
    assert all(database._pool.closed for database in created)
    assert not env.database._pool.closed
    expect_status(503, view.list)
    expect_status(503, env.catalog.for_user, env.owner, env.owner_library)
    assert len(created) == 1


@pytest.mark.parametrize("publication", ["html", "reference"])
def test_retrieval_skips_a_private_only_owner_until_a_publication(environment, publication):
    env = environment
    home = uploaded(env.owner_library, env.owner)
    home_id = public_id(env, env.owner, home["id"])
    env.member_store.save_file("private.html", "text/html", b"<p>Private attachment</p>")

    initial = env.catalog.retrieval_snapshot()["documents"]
    assert [document["itemId"] for document in initial] == [home_id]
    assert env.member["id"] not in env.catalog._libraries

    if publication == "html":
        item = uploaded(env.member_library, env.member, body=b"<p>Published by the member.</p>")
        member_id = public_id(env, env.member, item["id"])
    else:
        seed_snapshots(env.member_library, [reference("Published reference from the member.")])
        (item,) = env.member_library.list()["items"]
        member_id = public_id(env, env.member, item["id"])

    refreshed = env.catalog.retrieval_snapshot()["documents"]
    assert {document["itemId"] for document in refreshed} == {home_id, member_id}
    assert env.member["id"] in env.catalog._libraries
    assert "Private attachment" not in str(refreshed)


def test_cold_owner_open_keeps_cached_reads_available_and_shares_one_pool(environment, monkeypatch):
    env = environment
    catalog = env.catalog
    owner = catalog._owners(env.owner["id"])[0]
    member = catalog._owners(env.member["id"])[0]
    cached = catalog._library_for(owner)
    checking, release = Event(), Event()
    validate_root = PostgresDatabase.validate_file_root
    checks = []

    def pause_check(database, directory):
        checks.append(database.schema_prefix)
        checking.set()
        assert release.wait(5)
        return validate_root(database, directory)

    monkeypatch.setattr(PostgresDatabase, "validate_file_root", pause_check)
    with ThreadPoolExecutor(max_workers=3) as executor:
        first = executor.submit(catalog._library_for, member)
        try:
            assert checking.wait(5)
            second = executor.submit(catalog._library_for, member)
            assert executor.submit(catalog._library_for, owner).result(timeout=3) is cached
        finally:
            release.set()
        library = first.result(timeout=5)
        assert second.result(timeout=5) is library

    assert checks == [member["storage_prefix"]]


def test_close_waits_for_and_disposes_an_unpublished_owner_pool(environment, monkeypatch):
    catalog = environment.catalog
    owner = catalog._owners(environment.member["id"])[0]
    opened, release, draining = Event(), Event(), Event()
    stripe = Lock()
    open_library = catalog._open_library
    created = []

    class ObservedLock:
        def __enter__(self):
            if opened.is_set():
                draining.set()
            stripe.acquire()

        def __exit__(self, *_):
            stripe.release()

    def pause_open(scoped, *, published_only):
        library = open_library(scoped, published_only=published_only)
        created.append(library.owned_database)
        opened.set()
        assert release.wait(5)
        return library

    monkeypatch.setattr(catalog, "_owner_open_locks", (ObservedLock(),))
    monkeypatch.setattr(catalog, "_open_library", pause_open)
    with ThreadPoolExecutor(max_workers=2) as executor:
        opening = executor.submit(catalog._library_for, owner)
        try:
            assert opened.wait(5)
            closing_catalog = executor.submit(catalog.close)
            assert draining.wait(5)
            assert not closing_catalog.done()
        finally:
            release.set()
        expect_status(503, opening.result, 5)
        closing_catalog.result(timeout=5)

    assert not catalog._libraries
    assert len(created) == 1 and created[0]._pool.closed
    assert not environment.database._pool.closed


def test_fresh_views_use_current_roles_without_caching_an_old_admin_permission(environment):
    env = environment
    item = uploaded(env.owner_library, env.owner)
    elevated = env.catalog.for_user(env.member | {"role": "admin"}, env.member_library)
    ordinary = env.catalog.for_user(env.member, env.member_library)
    identifier = public_id(env, env.owner, item["id"])
    assert elevated.detail(identifier)["item"]["canRename"] is True
    assert ordinary.detail(identifier)["item"]["canRename"] is False
    expect_status(403, ordinary.rename, identifier, "No stale admin permission")


def test_upload_forces_the_request_actor_and_assigns_a_short_id(environment):
    env = environment
    view = env.catalog.for_user(env.member, env.member_library)
    result = view.upload([("new.html", "text/html", HTML)], "contract", uploader=env.owner)
    item = result["items"][0]
    assert len(item["id"]) == 12 and view.list()["items"] == [item]
    document_id = env.member_store.list_html_documents()[0][0]["id"]
    assert env.catalog.ids.resolve(item["id"]) == (env.member["id"], "html:" + document_id)
    assert item["uploaderName"] == "Member" and "ownerId" not in item
    assert item["lastModifiedBy"] == env.member["username"]
    assert env.member_store.list_files()[0]["uploader_id"] == env.member["id"]
    assert env.owner_store.list_files() == []


@pytest.mark.anyio
async def test_import_is_async_local_only_and_preserves_the_four_result_fields(environment):
    env = environment
    seed_snapshots(
        env.member_library, [reference("Historical reference")], modifier=env.member["username"]
    )
    env.owner_store.save_file("owner.html", "text/html", HTML)
    env.member_store.save_file("member.html", "text/html", HTML)
    view = env.catalog.for_user(env.member, env.member_library)
    first = await view.import_existing()
    assert first == {"files": 1, "references": 0, "skippedSynthetic": 0, "warnings": []}
    assert env.owner_library.list(source="reference")["items"] == []
    assert env.owner_store.list_files()[0]["retained"] is False
    assert env.member_store.list_files()[0]["retained"] is True
    (original,) = env.member_library.list(source="reference")["items"]
    assert original["lastModifiedBy"] == env.member["username"]
    assert original["lastModifiedAt"] == original["createdAt"]
    assert await view.import_existing() == {
        "files": 0,
        "references": 0,
        "skippedSynthetic": 0,
        "warnings": [],
    }
    assert env.member_library.list(source="reference")["items"] == [original]
    source_id = public_id(env, env.member, original["id"])
    owner_view = env.catalog.for_user(env.owner, env.owner_library)
    renamed = owner_view.rename(source_id, "Renamed reference")
    assert renamed["lastModifiedBy"] == env.owner["username"]
    assert renamed["lastModifiedAt"] > original["lastModifiedAt"]
    assert renamed["updatedAt"] == original["updatedAt"]
