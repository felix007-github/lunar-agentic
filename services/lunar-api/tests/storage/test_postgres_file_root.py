"""File metadata cannot be silently attached to another physical content root."""

from contextlib import closing

import pytest
from psycopg import Connection

from lunar_api.services.library.service import LibraryService
from tests.database import Store, database_for


def test_new_postgres_binding_survives_content_and_rejects_another_root(tmp_path):
    directory = tmp_path / "documents"
    database = database_for(tmp_path / "database")
    database.bind_file_root(directory)
    files = directory / "files"
    files.mkdir(parents=True)
    content = files / "retained-file"
    content.write_bytes(b"registered document content")
    database.bind_file_root(directory)
    with pytest.raises(ValueError, match="document directory"):
        database.bind_file_root(tmp_path / "unrelated")
    database.validate_file_root(directory)
    assert content.read_bytes() == b"registered document content"
    with closing(database.existing_connection("metadata")) as connection:
        assert connection.execute("SELECT path FROM storage_roots").fetchall() == [
            (str(directory.resolve()),)
        ]


def test_unregistered_existing_files_cannot_be_adopted_by_an_empty_database(tmp_path):
    directory = tmp_path / "documents"
    files = directory / "files"
    files.mkdir(parents=True)
    content = files / "retained-file"
    content.write_bytes(b"belongs to another metadata store")
    database = database_for(tmp_path / "empty-database")
    with pytest.raises(ValueError, match="registered database"):
        database.bind_file_root(directory)
    assert content.read_bytes() == b"belongs to another metadata store"
    with closing(database.existing_connection("metadata")) as connection:
        assert connection.execute("SELECT to_regclass('storage_roots')").fetchone()[0] is None


def test_empty_owner_probe_combines_publications_and_root_checks(tmp_path, monkeypatch):
    directory = tmp_path / "documents"
    database = database_for(tmp_path / "database")
    store = Store(directory, database=database)
    LibraryService(store)

    execute = Connection.execute
    statements = []

    def count_queries(connection, statement, *args, **kwargs):
        statements.append(statement)
        return execute(connection, statement, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Connection, "execute", count_queries)
        assert not database.has_owner_documents(
            database.schema_prefix, directory, published_only=True
        )
        assert len(statements) == 2
        statements.clear()
        with pytest.raises(ValueError, match="document directory"):
            database.has_owner_documents(
                database.schema_prefix, tmp_path / "wrong-root", published_only=True
            )
        assert len(statements) == 2

    store.save_file("published.txt", "text/plain", b"Published content", retain=True)
    assert database.has_owner_documents(database.schema_prefix, directory, published_only=True)
