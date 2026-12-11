"""Studio persistence contracts against a disposable PostgreSQL schema pair."""

import copy
import json
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest

from lunar_api.common.studio.errors import ServiceError
from tests.database import RetrievalStorage, RunStore

DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DATABASE_URL, reason="TEST_DATABASE_URL is not configured")


@pytest.fixture
def database():
    from psycopg import connect, sql

    from lunar_api.storage.database import PostgresDatabase

    prefix = "test_studio_" + uuid4().hex[:16]
    database = PostgresDatabase(DATABASE_URL, schema_prefix=prefix)
    try:
        yield database
    finally:
        database.close()
        with connect(DATABASE_URL, autocommit=True) as connection:
            for module in ("studio", "retrieval"):
                schema = database.schema_name(module)
                assert schema.startswith(prefix + "_")
                connection.execute(
                    sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema))
                )


@pytest.fixture
def request_body():
    fixtures = Path(__file__).parents[1] / "fixtures/provider-parity.json"
    return copy.deepcopy(json.loads(fixtures.read_text("utf-8"))[0]["request"])


def test_runs_persist_order_replay_and_restart_without_a_sqlite_file(
    database, tmp_path, request_body
):
    path = tmp_path / "unused" / "run-store"
    store = RunStore(path, database=database)
    identifier, cached = store.reserve(request_body)
    assert cached is None
    result = {"kind": "message", "message": "Saved in PostgreSQL"}
    store.finish(request_body["requestId"], result)

    reopened = RunStore(path, database=database)
    assert reopened.get(identifier)["status"] == "completed"
    assert reopened.reserve(request_body) == (identifier, result)
    with pytest.raises(ServiceError) as conflict:
        reopened.reserve({**request_body, "instruction": "A different request"})
    assert conflict.value.status == 409

    pending = {**request_body, "requestId": "postgres-pending"}
    pending_id, _ = reopened.reserve(pending)
    assert [item["id"] for item in reopened.list(request_body["documentId"])] == [
        pending_id,
        identifier,
    ]
    restarted = RunStore(path, database=database)
    restarted.interrupt_running()
    assert restarted.get(pending_id)["status"] == "interrupted"
    assert restarted.get(identifier)["status"] == "completed"
    assert not path.parent.exists()


def test_concurrent_studio_instances_reserve_one_request(database, tmp_path, request_body):
    path = tmp_path / "unused" / "run-store"
    # Initialize once; the following calls use independent pooled connections.
    RunStore(path, database=database).interrupt_running()
    started = Barrier(2)

    def reserve():
        started.wait(timeout=10)
        try:
            return RunStore(path, database=database).reserve(request_body)
        except ServiceError as error:
            return error.status

    with ThreadPoolExecutor(max_workers=2) as workers:
        results = list(workers.map(lambda _: reserve(), range(2)))
    assert results.count(409) == 1
    assert sum(isinstance(result, tuple) and result[1] is None for result in results) == 1


def test_retrieval_cache_upserts_and_publication_compare_and_swap(database, tmp_path):
    path = tmp_path / "unused" / "retrieval.db"
    storage = RetrievalStorage(path, database=database)
    storage.put_embeddings("model-1", {"one": [1.0, 0.0], "two": [0.0, 1.0]})
    storage.put_embeddings("model-1", {"one": [0.5, 0.5]})
    storage.put_embeddings("model-2", {"one": [2.0, 1.0]})
    assert storage.get_embeddings("model-1", ["one", "two", "absent"]) == {
        "one": [0.5, 0.5],
        "two": [0.0, 1.0],
    }
    assert storage.get_embeddings("model-2", ["one"]) == {"one": [2.0, 1.0]}

    storage.publish("document-1", "index-1", "digest-1", "storage-1", 2, "model-1", None)
    reopened = RetrievalStorage(path, database=database)
    with pytest.raises(ServiceError) as conflict:
        reopened.publish("document-1", "index-2", "digest-2", "late", 2, "model-1", None)
    assert conflict.value.code == "retrieval-publish-conflict"
    assert reopened.active_storage_id("document-1") == "storage-1"
    assert reopened.publication("index-1")["content_digest"] == "digest-1"

    with pytest.raises(ServiceError) as changed_version:
        reopened.publish("document-1", "index-1", "changed", "storage-2", 2, "model-1", "storage-1")
    assert changed_version.value.code == "retrieval-version-conflict"
    reopened.publish("document-1", "index-2", "digest-2", "storage-2", 2, "model-1", "storage-1")
    assert reopened.active_storage_id("document-1") == "storage-2"
    assert not path.parent.exists()
