import asyncio
import sqlite3
import threading

import pytest

from lunar_api.documents.storage import Store
from lunar_api.studio.core.errors import ServiceError
from lunar_api.studio.infrastructure.local_chat import LocalChatStore


def document_store(tmp_path):
    store = Store(tmp_path)
    pdf, _ = store.save_file("doc.pdf", "application/pdf", b"%PDF-1.4 test")
    html, _ = store.save_file("doc.html", "text/html", b"<html><body>Alpha</body></html>")
    case = store.create_review_case(pdf["id"], html["id"])
    return store, case["id"]


def test_local_chat_persists_to_document_owner_and_filters_nonmessage_fields(tmp_path):
    documents, document = document_store(tmp_path)

    async def scenario():
        store = LocalChatStore(documents)
        message = {
            "role": "user",
            "content": "hello",
            "status": "pending",
            "metadata_json": {"turnId": "turn"},
        }
        saved = await store.save(document, "turn-user", {**message, "operations": "not-persisted"})
        assert saved["review_case_id"] == document and saved["content"] == "hello"
        assert "operations" not in saved
        assert (await store.list(document))["items"] == [saved]
        assert await store.get(document, "missing") is None
        assert await LocalChatStore(Store(tmp_path)).get(document, "turn-user") == saved
        with pytest.raises(ServiceError) as failure:
            await store.list("another-document")
        assert failure.value.status == 404
        with pytest.raises(ServiceError) as failure:
            await store.save(document, "bad", {**message, "status": "not-a-status"})
        assert failure.value.code == "invalid-chat-request"

    asyncio.run(scenario())


def test_document_sqlite_runs_in_worker_thread_and_remaps_safe_errors():
    owner = threading.get_ident()

    class Storage:
        def get_chat_message(self, document, message):
            assert threading.get_ident() != owner
            return None

        def list_chat_messages(self, document, limit, before):
            assert threading.get_ident() != owner
            raise sqlite3.OperationalError("private database path")

    async def scenario():
        store = LocalChatStore(Storage())
        assert await store.get("document", "message") is None
        with pytest.raises(ServiceError) as failure:
            await store.list("document")
        assert failure.value.status == 503 and "private" not in failure.value.message

    asyncio.run(scenario())


def test_local_adapter_keeps_document_ownership_validation():
    class Storage:
        def get_chat_message(self, document, identifier):
            return {
                "id": identifier,
                "review_case_id": "another-document",
                "sequence": 1,
                "role": "user",
                "content": "hello",
                "status": "pending",
                "metadata_json": {},
                "created_at": "2026-11-21T00:00:00Z",
            }

    async def scenario():
        with pytest.raises(ServiceError) as failure:
            await LocalChatStore(Storage()).get("document", "message")
        assert failure.value.code == "invalid-chat-history"

    asyncio.run(scenario())


def test_cancel_waits_for_inflight_sqlite_before_releasing_turn_lock():
    entered, finish, completed = threading.Event(), threading.Event(), threading.Event()

    class Storage:
        def get_chat_message(self, document, identifier):
            entered.set()
            finish.wait(2)
            completed.set()
            return None

    async def scenario():
        task = asyncio.create_task(LocalChatStore(Storage()).get("document", "message"))
        await asyncio.to_thread(entered.wait, 2)
        task.cancel()
        await asyncio.sleep(0.01)
        assert not task.done()
        finish.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert completed.is_set()

    asyncio.run(scenario())
