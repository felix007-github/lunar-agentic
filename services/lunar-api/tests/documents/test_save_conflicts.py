"""Save versions prevent stale tabs from replacing accepted document content."""

import hashlib
from contextlib import closing

from tests.documents.test_file_cleanup import HTML, make_case


def test_stale_save_does_not_change_files_pins_or_document(client):
    store = client.app.state.documents.store
    case_id, _, _ = make_case(store)
    store.retain_all_files()
    endpoint = f"/api/review-cases/{case_id}"
    original = client.get(endpoint).json()
    assert original["html"] == HTML
    first = client.put(
        endpoint + "/html",
        json={"html": "<p>Another tab saved</p>", "expected_version": original["html_version"]},
    )
    assert first.status_code == 200, first.text
    snapshot = first.json()
    assert snapshot["html_version"] != original["html_version"]
    files = {path.name: path.read_bytes() for path in store.files_dir.iterdir()}
    with closing(store._connect()) as conn:
        pins = [dict(row) for row in conn.execute("SELECT * FROM library_files ORDER BY file_id")]
        assert len(pins) == 2
    rejected = "<p>This local draft must stay local</p>"
    conflict = client.put(
        endpoint + "/html",
        json={"html": rejected, "expected_version": original["html_version"]},
    )
    assert conflict.status_code == 409
    assert client.get(endpoint).json() == snapshot
    assert {path.name: path.read_bytes() for path in store.files_dir.iterdir()} == files
    assert not (store.files_dir / hashlib.sha256(rejected.encode()).hexdigest()).exists()
    with closing(store._connect()) as conn:
        assert [
            dict(row) for row in conn.execute("SELECT * FROM library_files ORDER BY file_id")
        ] == pins


def test_content_returning_to_the_same_bytes_still_conflicts_with_old_version(client):
    store = client.app.state.documents.store
    case_id, _, _ = make_case(store)
    endpoint = f"/api/review-cases/{case_id}"
    initial = client.get(endpoint).json()
    changed = client.put(
        endpoint + "/html",
        json={"html": "<p>Intermediate edit</p>", "expected_version": initial["html_version"]},
    ).json()
    restored = client.put(
        endpoint + "/html",
        json={"html": HTML, "expected_version": changed["html_version"]},
    )
    assert restored.status_code == 200, restored.text
    assert restored.json()["html_file_id"] == initial["html_file_id"]
    assert restored.json()["html_version"] not in {initial["html_version"], changed["html_version"]}
    assert (
        client.put(
            endpoint + "/html",
            json={"html": "<p>Old tab</p>", "expected_version": initial["html_version"]},
        ).status_code
        == 409
    )


def test_version_is_required_and_server_returns_sanitized_snapshot(client):
    store = client.app.state.documents.store
    case_id, _, _ = make_case(store)
    endpoint = f"/api/review-cases/{case_id}"
    initial = client.get(endpoint).json()
    assert client.put(endpoint + "/html", json={"html": "<p>No baseline</p>"}).status_code == 422
    assert client.get(endpoint).json() == initial
    saved = client.put(
        endpoint + "/html",
        json={
            "html": "<style>p{color:red}</style><p>Saved</p><script>bad()</script>",
            "expected_version": initial["html_version"],
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["html"] == "<p>Saved</p>"
    assert client.get(endpoint).json() == saved.json()
