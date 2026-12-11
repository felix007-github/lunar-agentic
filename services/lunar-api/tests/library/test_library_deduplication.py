"""Only paired files group; reference identity and hidden demo snapshots survive."""

import pytest

from tests.library.reference_fixtures import (
    reference,
    reference_id,
    seed_snapshots,
    stored_references,
)
from tests.library.test_library import environment as environment
from tests.library.test_library import upload

BODY = "The same source body, preserved exactly."
SOURCE_FIELDS = ("title", "jurisdiction", "year", "topic", "synthetic")


@pytest.fixture
def reference_catalog(environment):
    client, app = environment
    rows = [
        reference("DELIVERY-WEST-2021", BODY)
        | {"title": "Western delivery", "jurisdiction": "加州", "year": 2021},
        reference("DELIVERY-EAST-2025", BODY)
        | {"title": "Eastern delivery", "jurisdiction": "纽约州", "year": 2025},
        reference("DELIVERY-SOUTH-2024", BODY)
        | {"title": "Southern delivery", "jurisdiction": "新泽西州", "year": 2024},
        reference("PAYMENT-OTHER", "A different payment source."),
    ]
    seed_snapshots(app.state.library, rows, intake_source="search_import")
    return client, app, rows


def _list(client, **params):
    response = client.get("/api/library", params={"source": "reference", "size": 100} | params)
    assert response.status_code == 200, response.text
    return response.json()


def _assert_source(item, row):
    assert item["id"] == reference_id(row["id"])
    assert item["sourceId"] == row["id"]
    assert item["title"] == row["title"]
    assert item["synthetic"] == row["synthetic"]
    assert len(item["sources"]) == 1
    origin = item["sources"][0]
    assert origin["sourceId"] == row["id"]
    assert {key: origin[key] for key in SOURCE_FIELDS} == {key: row[key] for key in SOURCE_FIELDS}


def test_equal_body_references_keep_independent_identity_and_provenance(reference_catalog):
    client, _app, rows = reference_catalog
    result = _list(client)
    assert result["total"] == 4 and result["counts"] == {"file": 0, "reference": 4}
    items = {item["sourceId"]: item for item in result["items"]}
    for row in rows:
        _assert_source(items[row["id"]], row)
        detail = client.get("/api/library/items/" + reference_id(row["id"]))
        assert detail.status_code == 200, detail.text
        _assert_source(detail.json()["item"], row)
        assert detail.json()["content"] == row["text"]
        download = client.get("/api/library/items/" + reference_id(row["id"]) + "/download")
        assert download.status_code == 200 and download.content == row["text"].encode("utf-8")


def test_query_matches_each_sources_own_title_identifier_and_region(reference_catalog):
    client, _app, rows = reference_catalog
    for row in rows[:3]:
        for query in (row["title"], row["id"].lower(), row["jurisdiction"]):
            result = _list(client, q=query)
            assert result["total"] == 1, query
            _assert_source(result["items"][0], row)
    delivery = _list(client, q="delivery")
    assert delivery["total"] == 3
    assert {item["sourceId"] for item in delivery["items"]} == {row["id"] for row in rows[:3]}


def test_hidden_demos_do_not_affect_independent_reference_counts_or_pagination(reference_catalog):
    client, app, rows = reference_catalog
    hidden = reference("LEGACY-DEMO", BODY) | {"synthetic": True}
    seed_snapshots(app.state.library, [hidden])
    upload(client, [("separate.html", b"<p>A separate file.</p>", "text/html")])
    first, second, third = (_list(client, page=page, size=2) for page in (1, 2, 3))
    assert first["total"] == second["total"] == third["total"] == 4
    assert (
        first["counts"]
        == second["counts"]
        == third["counts"]
        == {
            "file": 1,
            "reference": 4,
        }
    )
    assert len(first["items"]) == len(second["items"]) == 2
    assert {item["sourceId"] for item in first["items"] + second["items"]} == {
        row["id"] for row in rows
    }
    assert third["items"] == []
    assert _list(client, source="all")["total"] == 5
    assert _list(client, q=hidden["id"])["total"] == 0


@pytest.mark.parametrize("difference", ["none", "content", "whitespace"])
def test_distinct_source_ids_stay_independent_even_with_identical_title_and_metadata(
    environment, difference
):
    client, app = environment
    first = reference("SOURCE-A", BODY) | {"title": "Shared title"}
    second = reference("SOURCE-B", BODY) | {"title": "Shared title"}
    if difference == "content":
        second["text"] = "A different body under the same title."
    elif difference == "whitespace":
        second["text"] += "\n"
    rows = [first, second]
    seed_snapshots(app.state.library, rows)
    result = _list(client)
    assert result["total"] == 2
    for row in rows:
        item = next(item for item in result["items"] if item["sourceId"] == row["id"])
        _assert_source(item, row)
        assert client.get("/api/library/items/" + item["id"]).json()["content"] == row["text"]


@pytest.mark.parametrize("source_index", [0, 1, 2])
def test_deleting_one_reference_keeps_other_same_body_sources_intact(
    reference_catalog, source_index
):
    client, _app, rows = reference_catalog
    original = rows
    removed = original[source_index]
    identifier = reference_id(removed["id"])
    response = client.delete("/api/library/items/" + identifier)
    assert response.status_code == 204, response.text
    assert client.get("/api/library/items/" + identifier).status_code == 404
    assert client.get("/api/library/items/" + identifier + "/download").status_code == 404
    assert _list(client)["total"] == 3
    for row in original:
        if row["id"] == removed["id"]:
            continue
        detail = client.get("/api/library/items/" + reference_id(row["id"]))
        assert detail.status_code == 200 and detail.json()["content"] == row["text"]
        _assert_source(detail.json()["item"], row)


def test_legacy_demo_snapshots_stay_hidden_readable_unchanged_and_individually_deletable(
    environment,
):
    client, app = environment
    legacy = [
        reference("LEGACY-DEMO-A", BODY) | {"synthetic": True},
        reference("LEGACY-DEMO-B", BODY) | {"synthetic": True},
    ]
    seed_snapshots(app.state.library, legacy)
    before = stored_references(app.state.library)
    assert client.post("/api/library/import").json() == {
        "files": 0,
        "references": 0,
        "skippedSynthetic": 0,
        "warnings": [],
    }
    assert stored_references(app.state.library) == before
    result = _list(client)
    assert result["total"] == 0 and result["counts"] == {"file": 0, "reference": 0}
    for row in legacy:
        assert _list(client, q=row["id"])["items"] == []
        identifier = reference_id(row["id"])
        detail = client.get("/api/library/items/" + identifier)
        assert detail.status_code == 200 and detail.json()["content"] == BODY
        _assert_source(detail.json()["item"], row)
        assert client.get("/api/library/items/" + identifier + "/download").content == BODY.encode()
    removed_id = reference_id(legacy[0]["id"])
    assert client.delete("/api/library/items/" + removed_id).status_code == 204
    assert client.get("/api/library/items/" + removed_id).status_code == 404
    remaining_id = reference_id(legacy[1]["id"])
    assert client.get("/api/library/items/" + remaining_id).status_code == 200
    assert len(stored_references(app.state.library)) == 1
    assert client.get("/api/library/items/" + removed_id).status_code == 404
    assert client.get("/api/library/items/" + remaining_id + "/download").content == BODY.encode()
