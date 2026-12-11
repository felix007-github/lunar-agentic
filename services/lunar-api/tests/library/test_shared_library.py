"""Shared documents use public IDs while application workloads remain owner-scoped."""

from contextlib import closing
from types import SimpleNamespace
from uuid import uuid4

import pytest

from lunar_api.common.company_aliases import CompanyAliases
from lunar_api.common.errors import ServiceError
from lunar_api.config import Settings
from lunar_api.repositories.auth.repository import AuthRepository
from lunar_api.repositories.library import contract_index
from lunar_api.repositories.library.contract_index import _search_key
from lunar_api.runtime.tenancy import user_settings
from lunar_api.services.library import shared as shared
from lunar_api.services.library.service import LibraryService
from lunar_api.services.library.shared import SharedLibraryCatalog
from lunar_api.storage.database import PostgresDatabase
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


def paired(library, user):
    return library.upload(
        [("paired.pdf", "application/pdf", PDF), ("paired.html", "text/html", HTML)],
        "report",
        uploader=user,
    )["items"][0]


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


def test_same_file_hash_and_reference_id_keep_each_owners_names_metadata_and_content(environment):
    env = environment
    left = uploaded(env.owner_library, env.owner, "owner.html", kind="law")
    right = uploaded(env.member_library, env.member, "member.html", kind="contract")
    assert left["id"] == right["id"]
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
    group = env.member_library.upload(
        [("paired.pdf", "application/pdf", PDF), ("paired.html", "text/html", original.encode())],
        "contract",
        uploader=env.member,
    )["items"][0]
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
    env.member_store.update_review_case_html(
        group["reviewCaseId"], revised, expected_version=group["htmlVersion"]
    )
    assert env.catalog.search_contracts(counterparty, company) == []
    (updated,) = env.catalog.search_contracts("青禾数据工坊", company)
    assert updated["itemId"] == item_id
    assert updated["blocks"][-1]["text"] == "服务费 90 元。"

    env.member_library.delete_review(group["reviewCaseId"])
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
    case = env.member_library.upload(
        [
            (f"{name}案例.pdf", "application/pdf", PDF),
            ("判例正文.html", "text/html", f"<p>法院核对{company}与{alias}的交付。</p>".encode()),
        ],
        "case",
        uploader=env.member,
    )["items"][0]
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
    pdf_id = public_id(env, env.owner, pdf["id"])
    reference_id = public_id(env, env.owner, ref["id"])
    assert set(hits) == {contract_id, case_id, pdf_id, reference_id}
    assert result["total"] == 4
    assert hits[contract_id]["matchedBlock"] == 1
    assert hits[case_id]["documentType"] == "case"
    assert hits[case_id]["matchedTerm"] == alias
    assert {"title", "itemId", "blocks", "matchedBlock", "documentType"} == hits[pdf_id].keys()
    assert hits[pdf_id]["matchedBlock"] is None and hits[pdf_id]["blocks"] == []
    assert name in hits[reference_id]["blocks"][0]["text"]
    assert env.catalog.search_related("栖原%") == {"items": [], "total": 0}
    assert [item["itemId"] for item in env.catalog.search_contracts(name, company)] == [contract_id]

    env.member_store.update_review_case_html(
        case["reviewCaseId"], "<p>澄明设计事务所的交付。</p>", expected_version=case["htmlVersion"]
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
    # The original PDF filename on the paired case remains searchable after renaming.
    assert limited["total"] == 3
    assert len(limited["items"]) == 1


def test_startup_migrates_existing_foreign_documents_before_read_only_catalog_access(environment):
    env = environment
    group = paired(env.member_library, env.member)
    case_id = group["reviewCaseId"]
    with closing(env.member_database.connect("documents")) as db, db:
        db.execute("ALTER TABLE review_cases DROP COLUMN html_version")
        db.execute("ALTER TABLE files RENAME COLUMN file_type TO content_type")
        for table in ("files", "review_cases", "library_references"):
            db.raw.execute(
                f"ALTER TABLE {table} DROP COLUMN last_modified_at, DROP COLUMN last_modified_by"
            )
        db.execute("DELETE FROM schema_migrations WHERE version IN (4,7,8,9)")
    idle_paths = user_settings(env.settings, env.database, env.idle).paths
    env.catalog.migrate_existing_documents()
    with closing(env.member_database.connect("documents")) as db:
        row = db.execute("SELECT html_version FROM review_cases WHERE id=?", (case_id,)).fetchone()
        assert len(row[0]) == 32
        assert db.execute("SELECT 1 FROM schema_migrations WHERE version=4").fetchone()
    # The owner has not opened its application since the upgrade. A different
    # user still gets a complete, versioned snapshot through the shared library.
    view = env.catalog.for_user(env.owner, env.owner_library)
    identifier = public_id(env, env.member, group["id"])
    detail = view.detail(identifier)
    assert detail["item"]["htmlVersion"] == row[0]
    assert detail["item"]["fileType"] == "application/vnd.lunar.review"
    assert {file["fileType"] for file in detail["item"]["files"]} == {
        "application/pdf",
        "text/html",
    }
    assert detail["item"]["lastModifiedAt"] is None
    assert detail["item"]["lastModifiedBy"] is None
    assert detail["content"] == HTML.decode()
    assert "reviewCaseId" not in detail["item"]
    renamed = view.rename(identifier, "Named during foreign access")
    assert renamed["lastModifiedAt"] > detail["item"]["updatedAt"]
    assert renamed["lastModifiedBy"] == env.owner["username"]
    assert not any(path.exists() for path in idle_paths.values())
    with closing(env.database.existing_connection("auth")) as db:
        assert (
            db.execute(
                "SELECT to_regclass(?)", (env.idle["storagePrefix"] + "_documents.files",)
            ).fetchone()[0]
            is None
        )


def test_legacy_identifiers_are_rejected_even_for_the_owner(environment):
    env = environment
    owner_only = uploaded(env.owner_library, env.owner)
    view = env.catalog.for_user(env.member, env.member_library)
    expect_status(404, view.detail, owner_only["id"])
    expect_status(404, view.resolve, owner_only["id"])
    assert view.detail(public_id(env, env.owner, owner_only["id"]))["content"] == HTML.decode()
    own = uploaded(env.member_library, env.member)
    assert own["id"] == owner_only["id"]
    expect_status(404, view.detail, own["id"])
    expect_status(404, view.detail, f"shared:{env.member['id']}:{own['id']}")
    assert view.detail(public_id(env, env.member, own["id"]))["item"]["canRename"]


def test_standalone_html_can_be_opened_by_an_admin_without_private_workspace_access(environment):
    env = environment
    item = uploaded(env.member_library, env.member)
    identifier = public_id(env, env.member, item["id"])
    member = env.catalog.for_user(env.member, env.member_library)
    admin = env.catalog.for_user(env.owner, env.owner_library)
    assert member.detail(identifier)["item"]["canOpenPrivateWorkspace"]
    assert admin.detail(identifier)["item"]["requiresReview"]

    opened = admin.open_html_review(identifier)
    assert set(opened) == {"itemId"}
    case_id = member.detail(opened["itemId"])["item"]["reviewCaseId"]
    assert opened["itemId"] == public_id(env, env.member, "review:" + case_id)
    expect_status(403, member.open_html_review, identifier)
    assert admin.open_html_review(opened["itemId"]) == opened
    assert env.owner_store.list_review_cases()[1] == 0
    review = admin.detail(opened["itemId"])
    assert review["content"] == HTML.decode()
    assert not review["item"]["canOpenPrivateWorkspace"]
    assert not review["item"]["requiresReview"]
    assert "reviewCaseId" not in review["item"]


def test_pair_variants_have_short_ids_and_private_workspace_flags_follow_the_actor(environment):
    env = environment
    group = paired(env.owner_library, env.owner)
    foreign = env.catalog.for_user(env.member, env.member_library)
    identifier = public_id(env, env.owner, group["id"])
    detail = foreign.detail(identifier)["item"]
    assert detail["id"] == identifier and "reviewCaseId" not in detail
    assert not any(
        detail[key]
        for key in (
            "canRename",
            "canDelete",
            "canDeleteReview",
            "canEdit",
            "canOpenPrivateWorkspace",
        )
    )
    for variant, original in zip(detail["files"], group["files"], strict=True):
        assert variant["id"] == public_id(env, env.owner, original["id"])
        assert not {"ownerId", "localId", "sourceId"} & variant.keys()
        item, content = foreign.resolve(variant["id"])
        assert item["id"] == variant["id"]
        assert content == (PDF if variant["fileType"] == "application/pdf" else HTML)
    owner_view = env.catalog.for_user(env.owner, env.owner_library)
    assert "reviewCaseId" not in owner_view.list(item_id=identifier)["items"][0]
    own = owner_view.detail(identifier)["item"]
    assert own["reviewCaseId"] == group["reviewCaseId"]
    assert all(
        own[key] for key in ("canRename", "canDeleteReview", "canEdit", "canOpenPrivateWorkspace")
    )
    assert own["canDelete"] is False
    env.owner_library.rename(group["id"], "Renamed group")
    downloaded, content = foreign.resolve(identifier, for_download=True)
    assert content == HTML and downloaded["fileType"] == "text/html"
    assert downloaded["filename"] == "Renamed group.html"


def test_other_members_can_read_but_cannot_rename_delete_or_remove_foreign_review(environment):
    env = environment
    item = uploaded(env.owner_library, env.owner, body=b"<p>Owner standalone</p>")
    group = paired(env.owner_library, env.owner)
    view = env.catalog.for_user(env.member, env.member_library)
    expect_status(403, view.rename, public_id(env, env.owner, item["id"]), "Forbidden change")
    expect_status(403, view.delete, public_id(env, env.owner, item["id"]))
    expect_status(403, view.delete_review, public_id(env, env.owner, group["id"]))
    expect_status(403, view.open_html_review, public_id(env, env.owner, item["id"]))
    expect_status(
        403,
        view.update_review_html,
        public_id(env, env.owner, group["id"]),
        "<p>Forbidden</p>",
        expected_version=group["htmlVersion"],
    )
    expect_status(404, view.delete, public_id(env, env.owner, "file:" + "f" * 64))
    assert env.owner_library.detail(item["id"])["item"]["title"] == "source.html"
    assert env.owner_store.get_review_case(group["reviewCaseId"])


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
    group = paired(env.member_library, env.member)
    permissions = admin.detail(public_id(env, env.member, group["id"]))["item"]
    assert permissions["canRename"] and permissions["canDeleteReview"]
    assert permissions["canEdit"] and not permissions["canOpenPrivateWorkspace"]
    admin.delete_review(public_id(env, env.member, group["id"]))
    assert len(env.member_store.list_files()) == 2
    assert all(row["retained"] for row in env.member_store.list_files())


def test_linked_file_aliases_are_readable_but_never_advertise_or_bypass_group_rename(environment):
    env = environment
    group = paired(env.member_library, env.member)
    view = env.catalog.for_user(env.member, env.member_library)
    for variant in group["files"]:
        item = view.detail(public_id(env, env.member, variant["id"]))["item"]
        assert not item["canRename"] and not item["canDelete"]
        expect_status(409, view.rename, item["id"], "Alias rename")
    expect_status(409, view.delete, public_id(env, env.member, group["id"]))


def test_review_deletion_requires_the_new_id_and_keeps_source_pins(environment):
    env = environment
    group = paired(env.member_library, env.member)
    identifier = public_id(env, env.member, group["id"])
    view = env.catalog.for_user(env.member, env.member_library)
    for legacy in (group["id"], group["reviewCaseId"], f"shared:{env.member['id']}:{group['id']}"):
        expect_status(404, view.delete_review, legacy)
    view.delete_review(identifier)
    expect_status(404, view.detail, identifier)
    assert {row["id"] for row in env.member_store.list_files()} == {
        variant["sourceId"] for variant in group["files"]
    }
    assert all(row["retained"] for row in env.member_store.list_files())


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


def test_exact_id_resolves_one_owner_and_preserves_shared_listing_permissions(
    environment, monkeypatch
):
    env = environment
    group = paired(env.owner_library, env.owner)
    uploaded(env.member_library, env.member)
    view = env.catalog.for_user(env.member, env.member_library)
    identifier = public_id(env, env.owner, group["id"])
    expected = next(item for item in view.list()["items"] if item["id"] == identifier)
    owners = env.catalog._owners
    checked = []

    def targeted_owners(owner_id=None):
        assert owner_id == env.owner["id"]
        checked.append(owner_id)
        return owners(owner_id)

    def forbidden(*_args, **_kwargs):
        pytest.fail("Exact shared ID lookup must not enumerate libraries or read document files")

    monkeypatch.setattr(env.catalog, "_owners", targeted_owners)
    for name in ("list", "_file_items", "_reference_items", "resolve"):
        monkeypatch.setattr(LibraryService, name, forbidden)
    for name in ("list_files", "list_review_cases", "file_path"):
        monkeypatch.setattr(type(env.owner_store), name, forbidden)

    exact = view.list(item_id=f"  {identifier}  ", size=1, document_type=["report"])
    assert exact["total"] == 1 and exact["items"] == [expected]
    assert exact["counts"] == {"file": 1, "reference": 0}
    assert "uploaderNames" not in exact
    assert checked == [env.owner["id"]]
    assert view.list(item_id=group["id"])["items"] == []
    assert view.list(item_id=identifier[:-1])["items"] == []
    assert checked == [env.owner["id"]]
    for variant in expected["files"]:
        assert view.list(item_id=variant["id"])["items"] == []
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
    uploaded(env.member_library, env.member)
    wrong = Settings(data_dir=env.settings.data_dir / "wrong-root", environ={}, env_file=None)
    catalog = SharedLibraryCatalog(wrong, env.database)
    try:
        view = catalog.for_user(env.owner, env.owner_library)
        with pytest.raises(ValueError, match="directory"):
            view.list()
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
    file_id = env.member_store.list_files()[0]["id"]
    assert env.catalog.ids.resolve(item["id"]) == (env.member["id"], "file:" + file_id)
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
    assert env.owner_library._reference_items() == []
    assert env.owner_store.list_files()[0]["retained"] is False
    assert env.member_store.list_files()[0]["retained"] is True
    (original,) = env.member_library._reference_items()
    assert original["lastModifiedBy"] == env.member["username"]
    assert original["lastModifiedAt"] == original["createdAt"]
    assert await view.import_existing() == {
        "files": 0,
        "references": 0,
        "skippedSynthetic": 0,
        "warnings": [],
    }
    assert env.member_library._reference_items() == [original]
    source_id = public_id(env, env.member, original["id"])
    owner_view = env.catalog.for_user(env.owner, env.owner_library)
    renamed = owner_view.rename(source_id, "Renamed reference")
    assert renamed["lastModifiedBy"] == env.owner["username"]
    assert renamed["lastModifiedAt"] > original["lastModifiedAt"]
    assert renamed["updatedAt"] == original["updatedAt"]
