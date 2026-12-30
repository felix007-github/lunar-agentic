"""PostgreSQL listing preserves Data Bank filters, facets, and cross-owner ordering."""

from contextlib import closing

import pytest

from lunar_api.services.library.service import LibraryService
from tests.library.reference_fixtures import reference, reference_id, seed_snapshots
from tests.library.test_shared_library import environment as environment
from tests.library.test_shared_library import public_id, uploaded, uploaded_pdf


def test_shared_pages_keep_global_facets_and_sort_ties(environment):
    env = environment
    uploaded(env.owner_library, env.owner, "Another owner's policy.html")
    owner_rows = [
        reference("COMMON-SAME", "Owner document"),
        reference("COMMON-LATEST", "Newest by updatedAt"),
        reference("COMMON-HIDDEN", "Synthetic document") | {"synthetic": True},
    ]
    member_rows = [
        reference("COMMON-SAME", "Member document"),
        reference("COMMON-TIED", "Another document with the same timestamp"),
        reference("COMMON-OLDER", "Oldest by lastModifiedAt"),
    ]
    seed_snapshots(env.owner_library, owner_rows, intake_source="search_import")
    seed_snapshots(env.member_library, member_rows, intake_source="search_import")
    with closing(env.owner_library._connect()) as db, db:
        db.execute(
            "UPDATE library_references SET last_modified_at=NULL, updated_at=? WHERE source_id=?",
            ("2026-02-01T00:00:00+00:00", "COMMON-LATEST"),
        )
    with closing(env.member_library._connect()) as db, db:
        db.execute(
            "UPDATE library_references SET last_modified_at=?, updated_at=? WHERE source_id=?",
            ("2025-12-01T00:00:00+00:00", "2026-03-01T00:00:00+00:00", "COMMON-OLDER"),
        )
    tied = [
        (reference_id("COMMON-SAME"), owner)
        for owner in sorted((env.owner, env.member), key=lambda user: user["id"])
    ]
    tied.append((reference_id("COMMON-TIED"), env.member))
    tied.sort(key=lambda row: row[0], reverse=True)
    expected = [public_id(env, env.owner, reference_id("COMMON-LATEST"))]
    expected.extend(public_id(env, owner, local_id) for local_id, owner in tied)
    expected.append(public_id(env, env.member, reference_id("COMMON-OLDER")))

    view = env.catalog.for_user(env.member, env.member_library)
    filters = {
        "source": "reference",
        "q": " coMMOn ",
        "title": "检索资料",
        "uploader": " 原始 ",
        "uploader_name": [" 原始文档 ", "Missing"],
        "document_type": ["uncategorized", "law"],
        "intake_source": ["search_import", "unrecorded"],
        "size": 1,
    }
    pages = [view.list(page=page, **filters) for page in range(1, 7)]

    assert [page["page"] for page in pages] == [1, 2, 3, 4, 5, 6]
    assert [item["id"] for page in pages for item in page["items"]] == expected
    assert all(page["total"] == 5 and page["size"] == 1 for page in pages)
    assert all(page["counts"] == {"file": 1, "reference": 5} for page in pages)
    assert all(page["uploaderNames"] == ["Owner", "原始文档"] for page in pages)
    assert pages[-1]["items"] == []
    assert not pages[0]["items"][0]["canRename"]
    assert pages[-2]["items"][0]["canRename"]


@pytest.mark.parametrize("shared", [False, True], ids=["local", "shared"])
def test_catalog_search_keeps_unicode_literal_and_cross_field_matching(environment, shared):
    env = environment
    unicode_uploader = {**env.owner, "displayName": "\u3000Équipe Straße\u00a0"}
    filename = "中国 Straße 100%_采购.html"
    uploaded(env.owner_library, unicode_uploader, filename, kind="law")
    uploaded(
        env.owner_library,
        env.owner,
        "中国 STRASSE 100XQ采购.html",
        body=b"<p>Wildcard decoy</p>",
        kind="law",
    )
    seed_snapshots(
        env.owner_library,
        [
            reference("ORIGIN", "Origin body") | {"title": r"计划\%_原始 Σς"},
            reference("DECOY", "Wildcard source")
            | {"title": "计划%_原始", "jurisdiction": "Other"},
        ],
    )
    catalog = env.catalog.for_user(env.owner, env.owner_library) if shared else env.owner_library

    matched = catalog.list(q="  STRASSE 100%_采  ", title="中国 Straße", uploader="éQUIPE STRASSE")
    assert matched["total"] == 1
    assert matched["items"][0]["title"] == filename
    assert matched["items"][0]["uploaderName"] == "Équipe Straße"
    assert catalog.list(title="100%_采")["total"] == 1
    assert catalog.list(uploader_name=["équipe Straße"])["total"] == 0

    cross_field = catalog.list(q="示例地区 2026", source="reference")
    assert [item["sourceId"] for item in cross_field["items"]] == ["ORIGIN"]
    assert cross_field["total"] == 1
    for term in (r"计划\%_原始", "σσ"):
        matches = catalog.list(q=term, source="reference")["items"]
        assert [item["sourceId"] for item in matches] == ["ORIGIN"]


@pytest.mark.parametrize("shared", [False, True], ids=["local", "shared"])
def test_listing_loads_details_only_for_the_returned_page(environment, monkeypatch, shared):
    env = environment
    uploaded(env.owner_library, env.owner, "A policy.html")
    uploaded(env.owner_library, env.owner, "Another policy.html", body=b"<p>Second policy</p>")
    uploaded_pdf(env.owner_library, env.owner)
    seed_snapshots(env.owner_library, [reference("A", "First source"), reference("B", "Second")])
    uploaded(env.member_library, env.member)
    catalog = env.catalog.for_user(env.owner, env.owner_library) if shared else env.owner_library

    def forbidden(*_args, **_kwargs):
        pytest.fail("Listing must avoid whole-store document reads and content file access")

    loaded = []

    def record(format_item):
        def format_row(*args, **kwargs):
            item = format_item(*args, **kwargs)
            loaded.append(item["id"])
            return item

        return format_row

    for name in ("list_files", "list_html_documents", "file_path"):
        monkeypatch.setattr(type(env.owner_store), name, forbidden)
    for name in ("_file_item", "_format_html_item", "_reference_item"):
        monkeypatch.setattr(
            LibraryService, name, staticmethod(record(getattr(LibraryService, name)))
        )

    listing = catalog.list(page=2, size=2)
    empty = catalog.list(page=99, size=2)

    assert len(listing["items"]) == 2
    assert listing["total"] == empty["total"] == (6 if shared else 5)
    assert empty["items"] == []
    assert len(loaded) == len(listing["items"])
