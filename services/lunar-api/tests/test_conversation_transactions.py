"""Cross-module writes either commit together or leave both stores unchanged."""

import sqlite3
from contextlib import closing
from uuid import uuid4

import pytest

from lunar_api.application.conversations import ConversationService
from lunar_api.citations.repository import CitationRepository
from lunar_api.common.errors import ServiceError
from lunar_api.search.services.tools import BASE_SKILL
from lunar_api.search.storage.repository import Repository


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def stores(tmp_path):
    search = Repository(tmp_path / "search.sqlite3")
    citations = CitationRepository(tmp_path / "citations.sqlite3")
    return search, citations, ConversationService(search, citations)


@pytest.mark.anyio
async def test_failed_detach_rolls_back_deleted_history_and_citation_links(stores, monkeypatch):
    search, citations, service = stores
    chat = search.create_conversation()
    document = await service.upload("sample.html", "<p>Sample</p>", 6, 0, chat["id"], "")
    request = str(uuid4())
    search.begin_turn(chat["id"], "你好", request)
    search.finish_turn(
        chat["id"],
        {
            "id": request,
            "text": "完成",
            "summary": {},
            "sources": [],
            "skillId": BASE_SKILL["id"],
        },
    )
    before = search.conversation(chat["id"])
    execution = search.execution(request)
    attached = citations.get(document["id"])
    detach = citations.detach_conversation

    def fail_after_write(*args, **kwargs):
        detach(*args, **kwargs)
        raise sqlite3.OperationalError("Injected failure after both stores were changed")

    monkeypatch.setattr(citations, "detach_conversation", fail_after_write)
    with pytest.raises(sqlite3.OperationalError):
        await service.delete(chat["id"])
    assert search.conversation(chat["id"]) == before
    assert search.execution(request) == execution
    assert citations.get(document["id"]) == attached
    assert not service.locks.locked()
    monkeypatch.setattr(citations, "detach_conversation", detach)
    await service.delete(chat["id"])
    assert search.conversations() == []
    assert citations.get(document["id"])["conversationId"] is None


@pytest.mark.anyio
async def test_failed_upload_link_leaves_no_orphan_document_or_chat_messages(stores, monkeypatch):
    search, citations, service = stores
    chat = search.create_conversation()
    attach = search.attach_citation

    def fail_after_write(*args, **kwargs):
        attach(*args, **kwargs)
        raise RuntimeError("Injected attachment failure")

    monkeypatch.setattr(search, "attach_citation", fail_after_write)
    with pytest.raises(RuntimeError):
        await service.upload("sample.html", "<p>Sample</p>", 6, 0, chat["id"], "")
    assert search.conversation(chat["id"]) == chat
    assert citations.list() == []
    monkeypatch.setattr(search, "attach_citation", attach)
    document = await service.upload("sample.html", "<p>Sample</p>", 6, 0, chat["id"], "")
    assert len(citations.list()) == 1
    assert search.conversation(chat["id"])["messages"][0]["citationDocumentId"] == document["id"]


@pytest.mark.anyio
async def test_failed_reattach_rolls_back_new_chat_and_can_retry_idempotently(stores, monkeypatch):
    search, citations, service = stores
    document = citations.create("sample.html", "<p>Sample</p>", 6, 0)
    save = citations.save

    def fail_after_write(*args, **kwargs):
        save(*args, **kwargs)
        raise RuntimeError("Injected citation commit failure")

    monkeypatch.setattr(citations, "save", fail_after_write)
    with pytest.raises(RuntimeError):
        await service.for_document(document["id"])
    assert search.conversations() == []
    assert citations.get(document["id"]) == document
    monkeypatch.setattr(citations, "save", save)
    first = await service.for_document(document["id"])
    second = await service.for_document(document["id"])
    assert first == second
    assert len(search.conversations()) == 1


@pytest.mark.anyio
async def test_wal_mode_cannot_silently_weaken_multi_file_atomicity(stores):
    search, citations, service = stores
    chat = search.create_conversation()
    document = await service.upload("sample.html", "<p>Sample</p>", 6, 0, chat["id"], "")
    with closing(search.connect()) as db:
        assert db.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    with pytest.raises(ServiceError) as error:
        await service.delete(chat["id"])
    assert error.value.status == 503
    assert search.conversation(chat["id"])["messages"]
    assert citations.get(document["id"])["conversationId"] == chat["id"]
