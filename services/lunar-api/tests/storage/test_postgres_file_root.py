"""File metadata cannot be silently attached to another physical content root."""

from contextlib import closing

import pytest

from tests.database import database_for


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
