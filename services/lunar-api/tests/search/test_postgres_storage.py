"""PostgreSQL transaction boundaries across conversation and citation storage."""

import pytest

from lunar_api.services.conversations import ConversationService
from tests.database import CitationRepository, Repository, database_for


@pytest.fixture
def database(tmp_path):
    return database_for(tmp_path / "database")


@pytest.mark.anyio
async def test_postgres_attachment_changes_rollback_and_survive_reopen(
    database, tmp_path, monkeypatch
):
    search_path = tmp_path / "search-store"
    citation_path = tmp_path / "citation-store"
    search = Repository(search_path, database=database)
    citations = CitationRepository(citation_path, database=database)
    service = ConversationService(search, citations)
    chat = search.create_conversation()
    document = await service.upload("source.html", "<p>原文</p>", 2, 0, chat["id"], "标注引用")
    before = search.conversation(chat["id"])
    original = citations.detach_conversation

    def fail_after_write(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError("planned transaction failure")

    monkeypatch.setattr(citations, "detach_conversation", fail_after_write)
    with pytest.raises(RuntimeError, match="planned"):
        await service.delete(chat["id"])
    assert search.conversation(chat["id"]) == before
    assert citations.get(document["id"])["conversationId"] == chat["id"]
    monkeypatch.setattr(citations, "detach_conversation", original)
    renamed = search.rename_conversation(chat["id"], "已重命名")
    reopened = Repository(search_path, database=database)
    assert reopened.conversation(chat["id"]) == renamed
    assert not search_path.exists() and not citation_path.exists()
    await service.delete(chat["id"])
    assert reopened.conversations() == []
    assert citations.get(document["id"])["conversationId"] is None
