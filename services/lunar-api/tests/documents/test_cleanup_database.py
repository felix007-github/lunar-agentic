"""Maintenance must use the active database and its matching content directory."""

from types import SimpleNamespace

import pytest

from tests.document_cleanup_command import document_cleanup as cleanup_files


def postgres_settings(directory):
    return SimpleNamespace(
        database_url="postgresql://unused/isolated_fixture",
        database_schema_prefix="test_cleanup",
        paths={"documents": directory},
    )


def test_postgres_cleanup_uses_injected_database_without_requiring_sqlite(tmp_path, monkeypatch):
    settings = postgres_settings(tmp_path)
    monkeypatch.setattr(cleanup_files.config, "Settings", lambda: settings)
    events = []

    class Database:
        def __init__(self, url, *, schema_prefix):
            assert url == settings.database_url
            assert schema_prefix == settings.database_schema_prefix
            events.append("connect")

        def existing_connection(self, module):
            assert module == "documents"
            return SimpleNamespace(close=lambda: None)

        def validate_file_root(self, directory):
            assert directory == tmp_path.resolve()

        def close(self):
            events.append("close")

    class Store:
        def __init__(self, directory, *, database):
            assert directory == tmp_path.resolve()
            assert isinstance(database, Database)

        def cleanup_unreferenced_files(self, *, older_than, dry_run):
            assert older_than.total_seconds() == 24 * 60 * 60
            assert dry_run is True
            events.append("preview")
            return {"dry_run": True, "removed_contents": 0}

    monkeypatch.setattr(cleanup_files, "PostgresDatabase", Database)
    monkeypatch.setattr(cleanup_files, "table_columns", lambda connection, table: {"id"})
    monkeypatch.setattr(cleanup_files, "Store", Store)
    assert cleanup_files.main(["--data-dir", str(tmp_path)]) == 0
    assert events == ["connect", "preview", "close"]
    assert not (tmp_path / "lunar-agent.db").exists()


@pytest.mark.parametrize("missing_schema", [True, False])
def test_postgres_cleanup_rejects_uninitialized_metadata(tmp_path, monkeypatch, missing_schema):
    monkeypatch.setattr(cleanup_files.config, "Settings", lambda: postgres_settings(tmp_path))
    closed = []

    class Database:
        def __init__(self, *args, **kwargs):
            pass

        def existing_connection(self, module):
            if missing_schema:
                raise ValueError("Schema does not exist")
            return SimpleNamespace(close=lambda: None)

        def validate_file_root(self, directory):
            assert directory == tmp_path.resolve()

        def close(self):
            closed.append(True)

    def unexpected_store(*args, **kwargs):
        pytest.fail("Cleanup must not initialize missing PostgreSQL metadata")

    monkeypatch.setattr(cleanup_files, "PostgresDatabase", Database)
    monkeypatch.setattr(cleanup_files, "table_columns", lambda connection, table: set())
    monkeypatch.setattr(cleanup_files, "Store", unexpected_store)
    with pytest.raises(SystemExit) as error:
        cleanup_files.main(["--apply"])
    assert error.value.code == 2
    assert closed == [True]
    assert not (tmp_path / "files").exists()


@pytest.mark.parametrize("apply", [False, True])
def test_postgres_cleanup_rejects_mismatched_file_directory(tmp_path, monkeypatch, apply):
    monkeypatch.setattr(
        cleanup_files.config, "Settings", lambda: postgres_settings(tmp_path / "active")
    )

    def unexpected_database(*args, **kwargs):
        pytest.fail("A mismatched content directory must be rejected before connecting")

    monkeypatch.setattr(cleanup_files, "PostgresDatabase", unexpected_database)
    arguments = ["--data-dir", str(tmp_path / "different")]
    if apply:
        arguments.append("--apply")
    with pytest.raises(SystemExit) as error:
        cleanup_files.main(arguments)
    assert error.value.code == 2


def test_failed_postgres_cleanup_never_falls_back_to_existing_sqlite(tmp_path, monkeypatch):
    psycopg = pytest.importorskip("psycopg")
    legacy = tmp_path / "lunar-agent.db"
    legacy.write_bytes(b"existing SQLite data must not be opened")
    monkeypatch.setattr(cleanup_files.config, "Settings", lambda: postgres_settings(tmp_path))

    def unavailable(*args, **kwargs):
        raise psycopg.OperationalError("private PostgreSQL connection details")

    def unexpected_store(*args, **kwargs):
        pytest.fail("PostgreSQL failure must never select a SQLite Store")

    monkeypatch.setattr(cleanup_files, "PostgresDatabase", unavailable)
    monkeypatch.setattr(cleanup_files, "Store", unexpected_store)
    with pytest.raises(SystemExit) as error:
        cleanup_files.main(["--apply"])
    assert error.value.code == 2
    assert legacy.read_bytes() == b"existing SQLite data must not be opened"


@pytest.mark.parametrize("apply", [False, True])
@pytest.mark.parametrize("has_legacy", [False, True])
def test_cleanup_requires_postgres_even_if_legacy_sqlite_exists(
    tmp_path, monkeypatch, apply, has_legacy, capsys
):
    legacy = tmp_path / "lunar-agent.db"
    if has_legacy:
        legacy.write_bytes(b"preserved legacy database")
    monkeypatch.setattr(
        cleanup_files.config,
        "Settings",
        lambda: SimpleNamespace(database_url=None, paths={"documents": tmp_path}),
    )

    def unexpected_store(*args, **kwargs):
        pytest.fail("Missing PostgreSQL configuration must not open a SQLite Store")

    monkeypatch.setattr(cleanup_files, "Store", unexpected_store)
    arguments = ["--data-dir", str(tmp_path)]
    if apply:
        arguments.append("--apply")
    with pytest.raises(SystemExit) as error:
        cleanup_files.main(arguments)
    assert error.value.code == 2
    assert "DATABASE_URL is required" in capsys.readouterr().err
    assert not (tmp_path / "files").exists()
    if has_legacy:
        assert legacy.read_bytes() == b"preserved legacy database"
    else:
        assert not legacy.exists()
