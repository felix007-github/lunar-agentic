from __future__ import annotations

from contextlib import closing
from pathlib import Path

import pytest

from tests.database import TestClient
from tests.factories import documents_app as create_app

from .test_review_cases import _upload_documents


def new_case(client: TestClient) -> str:
    _, html_id = _upload_documents(client)
    return client.post("/api/review-cases", json={"html_file_id": html_id}).json()["review_case_id"]


def endpoint(case_id: str) -> str:
    return f"/api/html-documents/{case_id}/chat-messages"


def test_messages_survive_restart_and_upsert_without_duplicates(client, tmp_path: Path):
    case_id = new_case(client)
    url = endpoint(case_id)
    assert client.get(url).json() == {"items": [], "has_more": False}
    user = {"role": "user", "content": "精简这个段落", "status": "complete"}
    assert (
        client.put(f"/api/review-cases/{case_id}/chat-messages/user-1", json=user).status_code
        == 200
    )
    assistant = {
        "role": "assistant",
        "content": "已生成修改提案",
        "status": "pending",
        "metadata_json": {"proposalId": "proposal-1", "replyTo": "user-1"},
    }
    first = client.put(f"{url}/assistant-1", json=assistant).json()
    assistant["status"] = "accepted"
    updated = client.put(f"{url}/assistant-1", json=assistant).json()
    assert client.get(f"{url}/assistant-1").json() == updated
    assert client.get(f"{url}/missing-message").status_code == 404
    assert updated["sequence"] == first["sequence"]
    assert updated["created_at"] == first["created_at"]
    with TestClient(create_app(data_dir=str(tmp_path))) as restarted:
        saved = restarted.get(url).json()["items"]
        assert [message["id"] for message in saved] == ["user-1", "assistant-1"]
        assert saved[1]["status"] == "accepted"
        assert saved[1]["metadata_json"] == assistant["metadata_json"]


def test_document_isolation_pagination_and_delete_cascade(client, tmp_path: Path):
    first, second = new_case(client), new_case(client)
    for case_id in [first, second]:
        for i in range(5):
            assert (
                client.put(
                    f"{endpoint(case_id)}/msg-{i}",
                    json={
                        "role": "assistant",
                        "content": f"{case_id}: {i}",
                        "status": "complete",
                    },
                ).status_code
                == 200
            )
    latest = client.get(endpoint(first), params={"limit": 2}).json()
    assert [m["id"] for m in latest["items"]] == ["msg-3", "msg-4"]
    assert latest["has_more"] is True
    older = client.get(
        endpoint(first),
        params={
            "limit": 3,
            "before": latest["items"][0]["sequence"],
        },
    ).json()
    assert [m["id"] for m in older["items"]] == ["msg-0", "msg-1", "msg-2"]
    assert older["has_more"] is False
    assert all(m["review_case_id"] == first for m in latest["items"] + older["items"])
    assert client.delete(f"/api/review-cases/{first}").status_code == 204
    assert client.get(endpoint(first)).status_code == 404
    assert client.get(f"/api/review-cases/{first}/chat-messages").status_code == 404
    assert len(client.get(endpoint(second)).json()["items"]) == 5
    with closing(client.app.state.documents.store._connect()) as conn:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM chat_messages WHERE document_id = ?", (first,)
            ).fetchone()[0]
            == 0
        )


def test_chat_table_added_to_existing_database(client, tmp_path: Path):
    case_id = new_case(client)
    with closing(client.app.state.documents.store._connect()) as conn, conn:
        conn.execute("DROP TABLE chat_messages")
    with TestClient(create_app(data_dir=str(tmp_path))) as migrated:
        assert migrated.get(f"/api/review-cases/{case_id}").status_code == 200
        assert migrated.get(endpoint(case_id)).json() == {"items": [], "has_more": False}


@pytest.mark.parametrize(
    "status", ["complete", "error", "stopped", "pending", "accepted", "rejected", "obsolete"]
)
def test_message_states(client, status):
    url = endpoint(new_case(client))
    response = client.put(
        f"{url}/message",
        json={
            "role": "assistant",
            "content": "message",
            "status": status,
        },
    )
    assert response.status_code == 200
    assert client.get(url).json()["items"][0]["status"] == status


@pytest.mark.parametrize(
    "patch",
    [
        {"role": "system"},
        {"status": "invalid"},
        {"content": ""},
        {"content": "x" * 200_001},
        {"metadata_json": {"large": "x" * 100_001}},
        {"proposal": {"operations": []}},
    ],
)
def test_invalid_messages_rejected(client, patch):
    url = endpoint(new_case(client))
    response = client.put(
        f"{url}/message",
        json={
            "role": "assistant",
            "content": "message",
            **patch,
        },
    )
    assert response.status_code == 422
    assert client.get(url).json()["items"] == []


def test_missing_case_and_invalid_page(client):
    assert client.get(endpoint("missing")).status_code == 404
    assert (
        client.put(
            f"{endpoint('missing')}/message",
            json={
                "role": "user",
                "content": "Hello",
            },
        ).status_code
        == 404
    )
    url = endpoint(new_case(client))
    for params in [{"limit": 0}, {"limit": 201}, {"before": 0}]:
        assert client.get(url, params=params).status_code == 422
