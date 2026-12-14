from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier
from uuid import uuid4

import pytest

from lunar_api.repositories.auth.repository import AuthRepository
from lunar_api.repositories.library import ids
from lunar_api.storage.database import PostgresDatabase
from tests.database import database_for


@pytest.fixture
def platform(tmp_path):
    database = database_for(tmp_path)
    auth = AuthRepository(database)
    users = []
    with auth.transaction() as db:
        for username in ("owner", "member"):
            identifier = uuid4().hex
            auth.create_user(
                db, identifier, username, username, "fixture", "member", "user_" + identifier[:24]
            )
            users.append(identifier)
    return database, users


def test_public_ids_retry_collisions_and_keep_owner_mappings(platform, monkeypatch):
    database, (owner, member) = platform
    store = ids.LibraryIdStore(database)
    local_id = "html:" + "a" * 32
    first, second = "0" * 12, "1" * 12
    candidates = iter([first, first, second])
    monkeypatch.setattr(ids, "token_hex", lambda _: next(candidates))

    assert store.ids_for(owner, [local_id, local_id]) == {local_id: first}
    assert store.ids_for(member, [local_id]) == {local_id: second}
    reopened = ids.LibraryIdStore(database)
    assert reopened.ids_for(owner, [local_id]) == {local_id: first}
    assert reopened.resolve(first) == (owner, local_id)
    assert reopened.resolve(second) == (member, local_id)
    assert reopened.resolve(f"shared:{owner}:{local_id}") is None


def test_concurrent_publication_returns_one_id_per_item(platform):
    database, (owner, _) = platform
    store = ids.LibraryIdStore(database)
    local_ids = ["file:" + "a" * 64, "html:" + "b" * 32]
    simultaneous = Barrier(4)

    def publish(_):
        simultaneous.wait(timeout=5)
        return store.ids_for(owner, local_ids)

    with ThreadPoolExecutor(max_workers=4) as executor:
        first, *results = executor.map(publish, range(4))
    assert all(result == first for result in results)
    assert len(set(first.values())) == len(local_ids)
    for local_id, public_id in first.items():
        assert store.resolve(public_id) == (owner, local_id)


def test_preexisting_public_review_ids_are_kept_as_distinct_html_ids(platform):
    database, (owner, _) = platform
    ids.LibraryIdStore(database)
    with closing(database.connect("auth")) as connection, connection:
        connection.execute("DELETE FROM schema_migrations WHERE version=4")
        connection.executemany(
            "INSERT INTO library_item_ids (id,owner_id,local_id) VALUES(?,?,?)",
            [(digit * 12, owner, "review:" + digit * 32) for digit in ("a", "b")],
        )
    reopened = PostgresDatabase(database.dsn, database.schema_prefix, max_size=1)
    try:
        store = ids.LibraryIdStore(reopened)
        expected = {"html:" + digit * 32: digit * 12 for digit in ("a", "b")}
        assert store.ids_for(owner, expected) == expected
        for local_id, public_id in expected.items():
            assert store.resolve(public_id) == (owner, local_id)
    finally:
        reopened.close()
