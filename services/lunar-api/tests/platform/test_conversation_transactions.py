"""Conversation write isolation and atomicity across Search and Citations."""

import asyncio
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from functools import partial
from uuid import uuid4

import psycopg
import pytest

from lunar_api.common.errors import ServiceError
from lunar_api.services.conversations import ConversationService
from tests.database import CitationRepository, Repository

_WAIT_SECONDS = 8


@pytest.fixture
def anyio_backend():
    return "asyncio", {"loop_factory": asyncio.SelectorEventLoop}


@pytest.fixture
def stores(tmp_path):
    search = Repository(tmp_path / "search-store")
    citations = CitationRepository(tmp_path / "citation-store")
    return search, citations, ConversationService(search, citations)


@contextmanager
def _lock_conversation_row(search, chat_id):
    # A physical row lock makes the real repository writer pause before commit.
    # The observer acquires no application lock and can't serialize other chats.
    with closing(search.connect()) as connection:
        row = connection.execute(
            "SELECT id FROM conversations WHERE id=? FOR UPDATE", (chat_id,)
        ).fetchone()
        assert row == (chat_id,)
        yield connection


def _wait_for_waiter(observer, blocker_pid, task):
    deadline = time.monotonic() + _WAIT_SECONDS
    while time.monotonic() < deadline:
        if task.done():
            task.result()
            pytest.fail("The supposed waiter finished before the blocking transaction.")
        observer.execute("SELECT pg_stat_clear_snapshot()")
        row = observer.execute(
            "SELECT pid FROM pg_stat_activity "
            "WHERE datname=current_database() AND ? = ANY(pg_blocking_pids(pid))",
            (blocker_pid,),
        ).fetchone()
        if row is not None:
            return row[0]
        time.sleep(0.01)
    pytest.fail(f"No PostgreSQL backend waited on transaction {blocker_pid}.")


def _reply(request_id):
    return {"id": request_id, "text": "完成", "summary": {}, "sources": []}


@pytest.mark.parametrize(
    ("operation", "expected_status"),
    (("begin", "pending"), ("finish", "complete"), ("cancel", "failed")),
)
def test_turn_writes_serialize_only_within_the_same_conversation(
    stores, operation, expected_status
):
    search, _, _ = stores
    target = search.create_conversation()["id"]
    other = search.create_conversation()["id"]
    first_request, next_request, other_request = (str(uuid4()) for _ in range(3))
    if operation != "begin":
        search.begin_turn(target, "第一条", first_request)
    write_first = {
        "begin": partial(search.begin_turn, target, "第一条", first_request),
        "finish": partial(search.finish_turn, target, _reply(first_request)),
        "cancel": partial(search.fail_cancelled_turn, target, first_request),
    }[operation]

    def complete_independent_turn():
        search.begin_turn(other, "另一个会话", other_request)
        return search.finish_turn(other, _reply(other_request))

    with ThreadPoolExecutor(max_workers=3) as workers:
        with _lock_conversation_row(search, target) as blocker:
            first = workers.submit(write_first)
            first_pid = _wait_for_waiter(blocker, blocker.raw.info.backend_pid, first)
            following = workers.submit(search.begin_turn, target, "第二条", next_request)
            _wait_for_waiter(blocker, first_pid, following)

            independent = workers.submit(complete_independent_turn)
            other_chat = independent.result(timeout=_WAIT_SECONDS)
            assert other_chat["messages"][-1]["status"] == "complete"
            assert not first.done()
            assert not following.done()

        first.result(timeout=_WAIT_SECONDS)
        following.result(timeout=_WAIT_SECONDS)

    messages = search.conversation(target)["messages"]
    assert [entry["id"] for entry in messages] == [
        f"user:{first_request}",
        f"assistant:{first_request}",
        f"user:{next_request}",
        f"assistant:{next_request}",
    ]
    assert messages[1]["status"] == expected_status
    assert messages[3]["status"] == "pending"


def test_concurrent_same_request_id_across_conversations_is_a_conflict(stores):
    search, _, _ = stores
    target = search.create_conversation()["id"]
    other = search.create_conversation()["id"]
    request_id = str(uuid4())

    with ThreadPoolExecutor(max_workers=2) as workers:
        with _lock_conversation_row(search, target) as blocker:
            first = workers.submit(search.begin_turn, target, "第一条", request_id)
            first_pid = _wait_for_waiter(blocker, blocker.raw.info.backend_pid, first)
            conflicting = workers.submit(search.begin_turn, other, "不能覆盖", request_id)
            _wait_for_waiter(blocker, first_pid, conflicting)

        first.result(timeout=_WAIT_SECONDS)
        with pytest.raises(ServiceError, match="请求编号已用于其他消息") as error:
            conflicting.result(timeout=_WAIT_SECONDS)

    assert error.value.status == 409
    assert search.for_request(request_id)["id"] == target
    assert search.conversation(other)["messages"] == []


def test_citation_upload_waits_for_pending_reply_to_commit(stores):
    search, citations, service = stores
    chat = search.create_conversation()["id"]
    request_id = str(uuid4())
    search.begin_turn(chat, "第一条", request_id)

    def upload():
        return asyncio.run(service.upload("sample.html", "<p>Sample</p>", 6, 0, chat, ""))

    with ThreadPoolExecutor(max_workers=2) as workers:
        with _lock_conversation_row(search, chat) as blocker:
            finish = workers.submit(search.finish_turn, chat, _reply(request_id))
            finish_pid = _wait_for_waiter(blocker, blocker.raw.info.backend_pid, finish)
            attachment = workers.submit(upload)
            _wait_for_waiter(blocker, finish_pid, attachment)

        finish.result(timeout=_WAIT_SECONDS)
        document = attachment.result(timeout=_WAIT_SECONDS)

    messages = search.conversation(chat)["messages"]
    assert messages[1]["requestId"] == request_id
    assert messages[1]["status"] == "complete"
    assert messages[2]["citationDocumentId"] == document["id"]
    assert citations.get(document["id"])["conversationId"] == chat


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
        },
    )
    before = search.conversation(chat["id"])
    execution = search.execution(request)
    attached = citations.get(document["id"])
    detach = citations.detach_conversation

    def fail_after_write(*args, **kwargs):
        detach(*args, **kwargs)
        raise psycopg.OperationalError("Injected failure after both stores were changed")

    monkeypatch.setattr(citations, "detach_conversation", fail_after_write)
    with pytest.raises(psycopg.OperationalError):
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
    with citations.transaction() as db:
        assert db.execute("SELECT COUNT(*) FROM citation_documents").fetchone()[0] == 0
    monkeypatch.setattr(search, "attach_citation", attach)
    document = await service.upload("sample.html", "<p>Sample</p>", 6, 0, chat["id"], "")
    with citations.transaction() as db:
        assert db.execute("SELECT COUNT(*) FROM citation_documents").fetchone()[0] == 1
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
async def test_mismatched_databases_cannot_weaken_cross_schema_atomicity(stores):
    from tests.database import database_for

    search, citations, service = stores
    chat = search.create_conversation()
    document = await service.upload("sample.html", "<p>Sample</p>", 6, 0, chat["id"], "")
    original = citations.database
    citations.database = database_for(search.path.parent / "different-target")
    try:
        with pytest.raises(ValueError, match="share"):
            await service.delete(chat["id"])
    finally:
        citations.database = original
    assert search.conversation(chat["id"])["messages"]
    assert citations.get(document["id"])["conversationId"] == chat["id"]
