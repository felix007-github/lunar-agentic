"""Only paired files group; reference identity and hidden demo snapshots survive."""

import copy
import hashlib
import json
from contextlib import closing

import pytest

from tests.test_library import environment as environment
from tests.test_library import reference, upload

BODY = "The same source body, preserved exactly."
SOURCE_FIELDS = ("title", "jurisdiction", "year", "topic", "synthetic")


@pytest.fixture
def reference_catalog(environment):
    client, app, tools, model = environment
    tools.rows = [
        reference("DELIVERY-WEST-2021", BODY)
        | {"title": "Western delivery", "jurisdiction": "加州", "year": 2021},
        reference("DELIVERY-EAST-2025", BODY)
        | {"title": "Eastern delivery", "jurisdiction": "纽约州", "year": 2025},
        reference("DELIVERY-SOUTH-2024", BODY)
        | {"title": "Southern delivery", "jurisdiction": "新泽西州", "year": 2024},
        reference("PAYMENT-OTHER", "A different payment source."),
    ]
    return client, app, tools, model


def _identifier(source_id):
    return "reference:" + hashlib.sha256(source_id.encode("utf-8")).hexdigest()


def _import(client, *, skipped=0):
    response = client.post("/api/library/import")
    assert response.status_code == 200, response.text
    assert response.json()["warnings"] == []
    assert response.json()["skippedSynthetic"] == skipped
    return response.json()["references"]


def _list(client, **params):
    response = client.get("/api/library", params={"source": "reference", "size": 100} | params)
    assert response.status_code == 200, response.text
    return response.json()


def _assert_source(item, row):
    assert item["id"] == _identifier(row["id"])
    assert item["sourceId"] == row["id"]
    assert item["title"] == row["title"]
    assert item["synthetic"] == row["synthetic"]
    assert len(item["sources"]) == 1
    origin = item["sources"][0]
    assert origin["sourceId"] == row["id"]
    assert {key: origin[key] for key in SOURCE_FIELDS} == {key: row[key] for key in SOURCE_FIELDS}


def _seed_snapshots(library, rows):
    """Model a pre-upgrade database without passing legacy demos through the importer."""
    stamp = "2026-01-01T00:00:00+00:00"
    with closing(library._connect()) as db, db:
        for row in rows:
            metadata = {key: row[key] for key in SOURCE_FIELDS if key != "title"}
            metadata["catalogFingerprint"] = "legacy-catalog"
            db.execute(
                "INSERT INTO library_references "
                "(id,source_id,title,content,metadata_json,created_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (
                    _identifier(row["id"]).split(":", 1)[1],
                    row["id"],
                    row["title"],
                    row["text"],
                    json.dumps(metadata, ensure_ascii=False, sort_keys=True),
                    stamp,
                    stamp,
                ),
            )


def _stored_rows(library):
    with closing(library._connect()) as db:
        return [
            dict(row)
            for row in db.execute("SELECT * FROM library_references ORDER BY id").fetchall()
        ]


def test_equal_body_references_keep_independent_identity_and_provenance(reference_catalog):
    client, _app, tools, model = reference_catalog
    assert _import(client) == 4
    result = _list(client)
    assert result["total"] == 4 and result["counts"] == {"file": 0, "reference": 4}
    items = {item["sourceId"]: item for item in result["items"]}
    for row in tools.rows:
        _assert_source(items[row["id"]], row)
        detail = client.get("/api/library/items/" + _identifier(row["id"]))
        assert detail.status_code == 200, detail.text
        _assert_source(detail.json()["item"], row)
        assert detail.json()["content"] == row["text"]
        download = client.get("/api/library/items/" + _identifier(row["id"]) + "/download")
        assert download.status_code == 200 and download.content == row["text"].encode("utf-8")
    assert model.calls == 0


def test_query_matches_each_sources_own_title_identifier_and_region(reference_catalog):
    client, _app, tools, _model = reference_catalog
    _import(client)
    for row in tools.rows[:3]:
        for query in (row["title"], row["id"].lower(), row["jurisdiction"]):
            result = _list(client, q=query)
            assert result["total"] == 1, query
            _assert_source(result["items"][0], row)
    delivery = _list(client, q="delivery")
    assert delivery["total"] == 3
    assert {item["sourceId"] for item in delivery["items"]} == {row["id"] for row in tools.rows[:3]}


def test_hidden_demos_do_not_affect_independent_reference_counts_or_pagination(reference_catalog):
    client, app, tools, _model = reference_catalog
    hidden = reference("LEGACY-DEMO", BODY) | {"synthetic": True}
    _seed_snapshots(app.state.library, [hidden])
    upload(client, [("separate.html", b"<p>A separate file.</p>", "text/html")])
    assert _import(client) == 4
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
        row["id"] for row in tools.rows
    }
    assert third["items"] == []
    assert _list(client, source="all")["total"] == 5
    assert _list(client, q=hidden["id"])["total"] == 0


@pytest.mark.parametrize("difference", ["none", "content", "whitespace"])
def test_distinct_source_ids_stay_independent_even_with_identical_title_and_metadata(
    environment, difference
):
    client, _app, tools, _model = environment
    first = reference("SOURCE-A", BODY) | {"title": "Shared title"}
    second = reference("SOURCE-B", BODY) | {"title": "Shared title"}
    if difference == "content":
        second["text"] = "A different body under the same title."
    elif difference == "whitespace":
        second["text"] += "\n"
    tools.rows = [first, second]
    assert _import(client) == 2
    result = _list(client)
    assert result["total"] == 2
    for row in tools.rows:
        item = next(item for item in result["items"] if item["sourceId"] == row["id"])
        _assert_source(item, row)
        assert client.get("/api/library/items/" + item["id"]).json()["content"] == row["text"]


@pytest.mark.parametrize("source_index", [0, 1, 2])
def test_deleting_one_reference_keeps_other_same_body_sources_and_tools_intact(
    reference_catalog, source_index
):
    client, _app, tools, _model = reference_catalog
    original = copy.deepcopy(tools.rows)
    assert _import(client) == 4
    removed = original[source_index]
    identifier = _identifier(removed["id"])
    response = client.delete("/api/library/items/" + identifier)
    assert response.status_code == 204, response.text
    assert client.get("/api/library/items/" + identifier).status_code == 404
    assert client.get("/api/library/items/" + identifier + "/download").status_code == 404
    assert _list(client)["total"] == 3
    for row in original:
        if row["id"] == removed["id"]:
            continue
        detail = client.get("/api/library/items/" + _identifier(row["id"]))
        assert detail.status_code == 200 and detail.json()["content"] == row["text"]
        _assert_source(detail.json()["item"], row)
    assert tools.rows == original
    assert _import(client) == 1
    assert _list(client)["total"] == 4
    assert _import(client) == 0


def test_repeat_import_preserves_source_ids_and_ignores_fingerprint_only_changes(reference_catalog):
    client, _app, tools, _model = reference_catalog
    assert _import(client) == 4
    before = _list(client)
    assert _import(client) == 0
    tools.fingerprint = "b" * 64
    assert _import(client) == 0
    assert _list(client) == before


def test_refreshing_one_sources_body_or_metadata_does_not_modify_same_body_neighbors(
    reference_catalog,
):
    client, _app, tools, _model = reference_catalog
    assert _import(client) == 4
    before = {
        row["id"]: client.get("/api/library/items/" + _identifier(row["id"])).json()
        for row in tools.rows
    }
    tools.rows[1].update(
        text="A revised source body.",
        title="Revised eastern delivery",
        jurisdiction="纽约市",
        year=2026,
    )
    tools.fingerprint = "c" * 64
    assert _import(client) == 1
    assert _list(client)["total"] == 4
    for index, row in enumerate(tools.rows):
        detail = client.get("/api/library/items/" + _identifier(row["id"])).json()
        _assert_source(detail["item"], row)
        assert detail["content"] == row["text"]
        if index != 1:
            assert detail == before[row["id"]]
    assert _list(client, q="Revised eastern delivery")["total"] == 1
    assert _import(client) == 0


def test_import_skips_demo_bodies_but_verifies_the_whole_catalog(reference_catalog):
    client, _app, tools, _model = reference_catalog
    original_ids = [row["id"] for row in tools.rows]
    samples = [
        reference("DEMO-DELIVERY", BODY) | {"synthetic": True},
        reference("DEMO-PAYMENT", "A demonstration payment record.") | {"synthetic": True},
    ]
    tools.rows = [samples[0], *tools.rows, samples[1]]
    tools.fail_after = samples[0]["id"]
    assert _import(client, skipped=2) == 4
    assert tools.calls == original_ids
    assert tools.verifications == 1
    for sample in samples:
        assert client.get("/api/library/items/" + _identifier(sample["id"])).status_code == 404
    tools.calls.clear()
    assert _import(client, skipped=2) == 0
    assert tools.calls == original_ids and tools.verifications == 2


@pytest.mark.parametrize("catalog_changed", [False, True])
def test_an_all_demo_catalog_is_still_verified_without_fetching_any_body(
    environment, catalog_changed
):
    client, app, tools, _model = environment
    tools.rows = [reference("SAMPLE-ONLY", BODY) | {"synthetic": True}]
    tools.changed = catalog_changed
    response = client.post("/api/library/import")
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["references"] == 0 and result["skippedSynthetic"] == 1
    assert bool(result["warnings"]) is catalog_changed
    assert tools.calls == [] and tools.verifications == 1
    assert _stored_rows(app.state.library) == []
    assert _list(client)["total"] == 0


def test_legacy_demo_snapshots_stay_hidden_readable_unchanged_and_individually_deletable(
    environment,
):
    client, app, tools, _model = environment
    legacy = [
        reference("LEGACY-DEMO-A", BODY) | {"synthetic": True},
        reference("LEGACY-DEMO-B", BODY) | {"synthetic": True},
    ]
    _seed_snapshots(app.state.library, legacy)
    before = _stored_rows(app.state.library)
    tools.rows = [row | {"text": "Changed upstream demo text."} for row in legacy]
    assert _import(client, skipped=2) == 0
    assert tools.calls == [] and tools.verifications == 1
    assert app.state.library._save_references(tools.rows, "d" * 64) == 0
    assert _stored_rows(app.state.library) == before
    result = _list(client)
    assert result["total"] == 0 and result["counts"] == {"file": 0, "reference": 0}
    for row in legacy:
        assert _list(client, q=row["id"])["items"] == []
        identifier = _identifier(row["id"])
        detail = client.get("/api/library/items/" + identifier)
        assert detail.status_code == 200 and detail.json()["content"] == BODY
        _assert_source(detail.json()["item"], row)
        assert client.get("/api/library/items/" + identifier + "/download").content == BODY.encode()
    removed_id = _identifier(legacy[0]["id"])
    assert client.delete("/api/library/items/" + removed_id).status_code == 204
    assert client.get("/api/library/items/" + removed_id).status_code == 404
    remaining_id = _identifier(legacy[1]["id"])
    assert client.get("/api/library/items/" + remaining_id).status_code == 200
    assert _import(client, skipped=2) == 0
    assert len(_stored_rows(app.state.library)) == 1
    assert client.get("/api/library/items/" + removed_id).status_code == 404
    tools.offline = True
    offline = client.post("/api/library/import").json()
    assert offline["references"] == 0 and offline["skippedSynthetic"] == 0
    assert offline["warnings"]
    assert client.get("/api/library/items/" + remaining_id + "/download").content == BODY.encode()
