"""Maintenance resolves an account's private storage through existing auth metadata."""

import json
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest

from tests.document_cleanup_command import document_cleanup as cleanup_files

IDENTIFIER = "1234567890abcdef1234567890abcdef"
PREFIX = "user_" + "a" * 24


@pytest.fixture
def maintenance(tmp_path, monkeypatch):
    settings = SimpleNamespace(
        database_url="postgresql://unused/isolated_fixture",
        database_schema_prefix="test_cleanup",
        data_dir=tmp_path,
        paths={role: tmp_path / role for role in ("documents", "studio", "search")},
        studio_config={},
        search_config={},
    )
    state = SimpleNamespace(
        settings=settings,
        databases=[],
        stores=[],
        queries=[],
        row={"id": IDENTIFIER, "storage_prefix": PREFIX},
        missing_auth=False,
        missing_documents=False,
        mismatched_root=False,
    )

    class Connection:
        def execute(self, statement, parameters):
            state.queries.append((statement, parameters))
            return SimpleNamespace(fetchone=lambda: state.row)

        def close(self):
            pass

    class Database:
        def __init__(self, url, *, schema_prefix):
            assert url == settings.database_url
            self.dsn, self.schema_prefix, self.closed = url, schema_prefix, False
            state.databases.append(self)

        def existing_connection(self, module, *, mapping_rows=False):
            if (module == "auth" and state.missing_auth) or (
                module == "documents" and state.missing_documents
            ):
                raise ValueError("No schema")
            assert module in {"auth", "documents"}
            return Connection()

        def validate_file_root(self, directory):
            if state.mismatched_root:
                raise ValueError("Another file root")

        def close(self):
            self.closed = True

    class Store:
        def __init__(self, directory, *, database):
            state.stores.append((directory, database))

        def cleanup_unreferenced_files(self, *, older_than, dry_run):
            assert older_than.total_seconds() == 86400
            return {"dry_run": dry_run, "removed_contents": 0}

    monkeypatch.setattr(cleanup_files.config, "Settings", lambda: settings)
    monkeypatch.setattr(cleanup_files, "PostgresDatabase", Database)
    monkeypatch.setattr(cleanup_files, "Store", Store)
    monkeypatch.setattr(cleanup_files, "table_columns", lambda *_: {"id", "storage_prefix"})
    return state


@pytest.mark.parametrize("apply", [False, True])
def test_user_cleanup_selects_only_the_registered_namespace_and_content_root(
    maintenance, capsys, apply
):
    arguments = ["--user-id", str(UUID(IDENTIFIER))]
    if apply:
        arguments.append("--apply")
    assert cleanup_files.main(arguments) == 0
    report = json.loads(capsys.readouterr().out)
    expected = maintenance.settings.data_dir / "users" / IDENTIFIER / "documents"
    assert Path(report["data_dir"]) == expected.resolve()
    assert report["user_id"] == IDENTIFIER
    assert report["dry_run"] is not apply
    assert [database.schema_prefix for database in maintenance.databases] == [
        "test_cleanup",
        PREFIX,
    ]
    assert maintenance.queries == [
        ("SELECT id,storage_prefix FROM users WHERE id=?", (IDENTIFIER,))
    ]
    assert maintenance.stores == [(expected.resolve(), maintenance.databases[-1])]
    assert all(database.closed for database in maintenance.databases)
    assert not expected.exists()


def test_original_user_cleanup_reuses_base_storage_without_another_database(maintenance):
    maintenance.row["storage_prefix"] = maintenance.settings.database_schema_prefix
    assert cleanup_files.main(["--user-id", IDENTIFIER]) == 0
    assert len(maintenance.databases) == 1
    assert maintenance.stores[0][0] == maintenance.settings.paths["documents"].resolve()


@pytest.mark.parametrize("missing", ["missing_auth", "missing_documents"])
def test_user_cleanup_refuses_missing_metadata_without_creating_a_store(maintenance, missing):
    setattr(maintenance, missing, True)
    with pytest.raises(SystemExit) as failure:
        cleanup_files.main(["--user-id", IDENTIFIER, "--apply"])
    assert failure.value.code == 2
    assert not maintenance.stores
    assert all(database.closed for database in maintenance.databases)
    assert not (maintenance.settings.data_dir / "users").exists()


def test_user_cleanup_rejects_unknown_account_before_constructing_its_database(maintenance):
    maintenance.row = None
    with pytest.raises(SystemExit) as failure:
        cleanup_files.main(["--user-id", IDENTIFIER])
    assert failure.value.code == 2
    assert len(maintenance.databases) == 1
    assert maintenance.databases[0].closed
    assert not maintenance.stores


@pytest.mark.parametrize("prefix", ["public", "../escape", "user_" + "b" * 23])
def test_user_cleanup_rejects_invalid_registered_storage_identity(maintenance, prefix):
    maintenance.row["storage_prefix"] = prefix
    with pytest.raises(SystemExit) as failure:
        cleanup_files.main(["--user-id", IDENTIFIER])
    assert failure.value.code == 2
    assert len(maintenance.databases) == 1
    assert not maintenance.stores


def test_user_cleanup_cannot_use_another_users_content_root(maintenance):
    with pytest.raises(SystemExit) as failure:
        cleanup_files.main(
            ["--user-id", IDENTIFIER, "--data-dir", str(maintenance.settings.paths["documents"])]
        )
    assert failure.value.code == 2
    assert len(maintenance.databases) == 1
    assert not maintenance.stores


def test_user_cleanup_refuses_a_database_bound_to_another_directory(maintenance):
    maintenance.mismatched_root = True
    with pytest.raises(SystemExit) as failure:
        cleanup_files.main(["--user-id", IDENTIFIER, "--apply"])
    assert failure.value.code == 2
    assert not maintenance.stores
    assert all(database.closed for database in maintenance.databases)


@pytest.mark.parametrize("identifier", ["../other", "not-a-user", IDENTIFIER.upper()])
def test_invalid_user_identifier_is_rejected_before_loading_configuration(monkeypatch, identifier):
    def unexpected():
        pytest.fail("An invalid account id must be rejected before loading deployment settings")

    monkeypatch.setattr(cleanup_files.config, "Settings", unexpected)
    with pytest.raises(SystemExit) as failure:
        cleanup_files.main(["--user-id", identifier])
    assert failure.value.code == 2


def test_real_user_cleanup_keeps_original_workspace_files(tmp_path, monkeypatch, capsys):
    import psycopg
    from psycopg import sql

    from lunar_api.config import Settings
    from lunar_api.repositories.documents.store import Store
    from lunar_api.runtime.tenancy import user_settings
    from lunar_api.services.auth.service import AuthService
    from lunar_api.storage.database import PostgresDatabase
    from tests.database import database_for

    database = database_for(tmp_path / "account-database")
    settings = Settings(
        data_dir=tmp_path,
        database_url=database.dsn,
        database_schema_prefix=database.schema_prefix,
        env_file=None,
        environ={},
    )
    accounts = AuthService(database)
    accounts.register("cleanup-admin", "Maintenance-password-10!")
    member = accounts.register("cleanup-member", "Maintenance-password-10!").user
    prefix = member["storagePrefix"]
    private = PostgresDatabase(database.dsn, prefix, max_size=2)
    try:
        selected = user_settings(settings, database, member)
        private.bind_file_root(selected.paths["documents"])
        database.bind_file_root(settings.paths["documents"])
        original_store = Store(settings.paths["documents"], database=database)
        private_store = Store(selected.paths["documents"], database=private)
        original, _ = original_store.save_file(
            "original.html", "text/html", b"<p>Keep owner file</p>"
        )
        orphan, _ = private_store.save_file(
            "private.html", "text/html", b"<p>Expired user file</p>"
        )
        for store, file in ((original_store, original), (private_store, orphan)):
            with closing(store._connect()) as connection, connection:
                connection.execute(
                    "UPDATE files SET created_at=?,pending_upload_at=NULL WHERE id=?",
                    ("2000-01-01T00:00:00+00:00", file["id"]),
                )
        monkeypatch.setattr(cleanup_files.config, "Settings", lambda: settings)
        assert cleanup_files.main(["--user-id", member["id"]]) == 0
        preview = json.loads(capsys.readouterr().out)
        assert preview["candidate_count"] == 1
        assert preview["dry_run"] is True
        assert private_store.file_path(orphan["id"]).exists()
        assert cleanup_files.main(["--user-id", member["id"], "--apply"]) == 0
        assert json.loads(capsys.readouterr().out)["removed_contents"] == 1
        assert not (private_store.files_dir / orphan["id"]).exists()
        assert original_store.file_path(original["id"]).read_bytes() == b"<p>Keep owner file</p>"
    finally:
        private.close()
        with psycopg.connect(database.dsn, autocommit=True) as connection:
            schemas = connection.execute(
                "SELECT nspname FROM pg_namespace WHERE left(nspname,%s)=%s",
                (len(prefix) + 1, prefix + "_"),
            ).fetchall()
            for (name,) in schemas:
                connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(name)))
