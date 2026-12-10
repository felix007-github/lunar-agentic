"""Search, citation transactions and graph-state migration on PostgreSQL."""

import asyncio
import copy
import os
import sys
from unittest.mock import patch
from uuid import uuid4

import pytest
from langgraph.checkpoint.base import empty_checkpoint

from tests.database import CitationRepository
from lunar_api.conversation_service import ConversationService
from lunar_api.search.storage.checkpoints import (
    PostgresCheckpointTarget,
    open_checkpoints,
)
from tests.database import Repository
from lunar_api.search.services.agent import SearchAgent
from lunar_api.search.services.tools import LegalTools, task_for
from lunar_api.storage.database import PostgresDatabase
from tests.search.test_checkpoints import scoped_skill, summary_for
from tests.search.tools_service import ensure_tools


@pytest.fixture
def anyio_backend():
    if sys.platform == "win32":
        return "asyncio", {"loop_factory": asyncio.SelectorEventLoop}
    return "asyncio", {"loop_factory": asyncio.SelectorEventLoop}


@pytest.fixture
def database():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is required for PostgreSQL integration tests")
    import psycopg
    from psycopg import sql

    prefix = "test_search_" + uuid4().hex[:16]
    database = PostgresDatabase(url, schema_prefix=prefix)
    try:
        yield database
    finally:
        database.close()
        with psycopg.connect(url, autocommit=True) as connection:
            schemas = connection.execute(
                "SELECT nspname FROM pg_namespace WHERE left(nspname, %s) = %s",
                (len(prefix) + 1, prefix + "_"),
            ).fetchall()
            for (name,) in schemas:
                connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(name)))


def test_checkpoint_target_does_not_expose_credentials_and_rejects_unsafe_schema():
    target = PostgresCheckpointTarget("postgresql://test:private@example.test/db")
    assert "private" not in repr(target)
    with pytest.raises(ValueError, match="schema"):
        PostgresCheckpointTarget("postgresql://unused", "bad; DROP SCHEMA public")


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


async def saved_history(path):
    first = empty_checkpoint()
    first.update(
        id="00000000-0000-6000-8000-000000000001",
        channel_values={"task": {"question": "保留状态"}, "selected": ["source-1"]},
        channel_versions={"task": "1", "selected": "1"},
    )
    initial = {"configurable": {"thread_id": "saved-thread", "checkpoint_ns": "legal:one"}}
    async with open_checkpoints(path) as saver:
        parent = await saver.aput(
            initial, first, {"source": "input", "step": -1}, first["channel_versions"]
        )
        await saver.aput_writes(
            parent,
            [("selected", ["source-1"]), ("__error__", "retry")],
            "task-1",
            "0.1",
        )
        second = copy.deepcopy(first)
        second.update(id="00000000-0000-6000-8000-000000000002", ts="2026-12-10T00:00:00Z")
        second["channel_values"]["selected"] = ["source-1", "source-2"]
        second["channel_versions"]["selected"] = "2"
        current = await saver.aput(
            parent, second, {"source": "loop", "step": 0}, second["channel_versions"]
        )
    return parent, current


@pytest.mark.anyio
async def test_checkpoint_history_parents_and_pending_writes_survive_reopen(database):
    target = PostgresCheckpointTarget(database.dsn, database.schema_name("checkpoints"))
    parent, current = await saved_history(target)
    async with open_checkpoints(target) as saver:
        restored_parent = await saver.aget_tuple(parent)
        restored = await saver.aget_tuple(current)
        assert restored.parent_config == parent
        assert restored.checkpoint["channel_values"]["selected"] == ["source-1", "source-2"]
        assert restored_parent.pending_writes == [
            ("task-1", "__error__", "retry"),
            ("task-1", "selected", ["source-1"]),
        ]


@pytest.mark.anyio
async def test_postgres_agent_resumes_saved_tools_without_repeating_them(database):
    ensure_tools()
    target = PostgresCheckpointTarget(database.dsn, database.schema_name("checkpoints"))
    task, skill = task_for("ny-delivery"), scoped_skill()

    async def interrupted_summary(messages):
        raise RuntimeError("planned summary interruption")

    agent = SearchAgent(target)
    with pytest.raises(RuntimeError, match="planned summary"):
        await agent.execute(task, skill, interrupted_summary, run_id="postgres-resume")
    restored = SearchAgent(target)
    assert (await restored.snapshot("postgres-resume")).next == ("compose_summary",)

    async def completed_summary(messages):
        return summary_for(messages)

    with patch.object(
        LegalTools, "execute_step", side_effect=AssertionError("Committed tools repeated")
    ):
        result = await restored.execute(
            task,
            skill,
            completed_summary,
            run_id="postgres-resume",
            resume=True,
        )
    assert result["evaluation"]["passed"]
    assert (await restored.snapshot("postgres-resume")).next == ()
