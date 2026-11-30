import hashlib
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from lunar_api import data_migration as migration


@pytest.fixture
def sources(tmp_path):
    result = {}
    for role in migration.ROLES:
        path = tmp_path / ("source-" + role)
        path.mkdir()
        result[role] = path
    return result


def database(path, *, wal=False):
    connection = sqlite3.connect(path)
    if wal:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA wal_autocheckpoint=0")
    connection.executescript("""
        CREATE TABLE items(id INTEGER PRIMARY KEY AUTOINCREMENT, text TEXT, data BLOB);
        CREATE INDEX item_text ON items(text);
        CREATE TABLE links(key TEXT PRIMARY KEY, value REAL) WITHOUT ROWID;
        CREATE VIEW visible_items AS SELECT id,text FROM items;
        PRAGMA user_version=7;
        PRAGMA application_id=1234;
    """)
    connection.executemany(
        "INSERT INTO items(text,data) VALUES (?,?)",
        [
            ("private-row-value", b"\x00\x01\xff"),
            ("Unicode \u8d44\u6599", None),
            (None, b""),
        ],
    )
    connection.execute("INSERT INTO links VALUES ('condition', 1.5)")
    connection.commit()
    return connection


def fingerprint(directory):
    return {
        p.relative_to(directory).as_posix(): (
            p.stat().st_size,
            p.stat().st_mtime_ns,
            p.stat().st_ctime_ns,
            hashlib.sha256(p.read_bytes()).hexdigest(),
        )
        for p in directory.rglob("*")
        if p.is_file()
    }


def stages(parent, target="data"):
    return list(parent.glob("." + target + ".migration-*"))


def test_all_roles_publish_verified_files_and_logical_databases_once(sources, tmp_path):
    documents = sources["documents"]
    content = documents / "files"
    content.mkdir()
    (content / "document.html").write_bytes(b"<html>private-file-content</html>")
    (content / "empty-directory").mkdir()
    (sources["search"] / "report.json").write_text('{"test":true}', "utf-8")
    with closing(database(documents / "lunar-agent.db")):
        pass
    before = {name: fingerprint(path) for name, path in sources.items()}
    target = tmp_path / "data"
    report = migration.migrate_data(sources, target)
    assert report["schemaVersion"] == "lunar-data-migration/v1"
    assert set(report["roles"]) == set(migration.ROLES) and report["archives"] == {}
    assert (target / "documents/files/empty-directory").is_dir()
    assert (
        target / "documents/files/document.html"
    ).read_bytes() == b"<html>private-file-content</html>"
    assert (target / "search/report.json").read_bytes() == b'{"test":true}'
    assert json.loads((target / migration.MANIFEST).read_bytes()) == report
    assert "private-row-value" not in json.dumps(report)
    assert "private-file-content" not in json.dumps(report)
    assert {name: fingerprint(path) for name, path in sources.items()} == before
    db = next(item for item in report["roles"]["documents"]["files"] if item["kind"] == "sqlite")
    assert db["userVersion"] == 7 and db["applicationId"] == 1234
    assert len(db["schemaHash"]) == 64
    assert {item["name"]: item["rowCount"] for item in db["tables"]} == {
        "items": 3,
        "links": 1,
        "sqlite_sequence": 1,
    }
    with closing(sqlite3.connect(target / "documents/lunar-agent.db")) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert connection.execute("SELECT text,data FROM items ORDER BY id").fetchall()[0] == (
            "private-row-value",
            b"\x00\x01\xff",
        )
    assert not stages(tmp_path)
    with pytest.raises(migration.MigrationError) as failure:
        migration.migrate_data(sources, target)
    assert failure.value.code == "target-exists"


def test_wal_commits_are_preserved_without_any_source_reader_side_effects(sources, tmp_path):
    path = sources["studio"] / "runs.sqlite3"
    with closing(database(path, wal=True)) as writer:
        writer.execute("INSERT INTO items(text) VALUES ('committed-in-WAL')")
        writer.commit()
        assert Path(str(path) + "-wal").stat().st_size > 0
        before = fingerprint(sources["studio"])
        report = migration.migrate_data(sources, tmp_path / "data")
        assert fingerprint(sources["studio"]) == before
        assert set(report["roles"]["studio"]["sqliteSidecars"]) == {
            "runs.sqlite3-wal",
            "runs.sqlite3-shm",
        }
        with closing(sqlite3.connect(tmp_path / "data/studio/runs.sqlite3")) as restored:
            assert restored.execute("SELECT count(*) FROM items").fetchone()[0] == 4
        assert not list((tmp_path / "data").rglob("*-wal"))
        assert not list((tmp_path / "data").rglob("*-shm"))


def test_sqlite_header_without_extension_and_fts_shadow_tables(sources, tmp_path):
    path = sources["search"] / "catalog"
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("CREATE VIRTUAL TABLE docs USING fts5(title,text)")
        connection.execute("INSERT INTO docs VALUES ('delivery','agreement')")
        connection.commit()
    report = migration.migrate_data(sources, tmp_path / "data")
    files = report["roles"]["search"]["files"]
    assert files[0]["kind"] == "sqlite"
    assert {table["name"] for table in files[0]["tables"]} >= {"docs", "docs_data", "docs_idx"}


def test_corrupt_candidate_database_refuses_all_four_roles_and_cleans_private_stage(
    sources, tmp_path
):
    (sources["documents"] / "keep.txt").write_text("source-remains", "utf-8")
    (sources["search"] / "invalid.db").write_bytes(b"private-invalid-database-value")
    before = {name: fingerprint(path) for name, path in sources.items()}
    with pytest.raises(migration.MigrationError) as failure:
        migration.migrate_data(sources, tmp_path / "data")
    assert failure.value.code == "invalid-sqlite"
    assert "private-invalid" not in str(failure.value)
    assert not (tmp_path / "data").exists() and not stages(tmp_path)
    assert {name: fingerprint(path) for name, path in sources.items()} == before


def test_same_rowcount_but_changed_logical_content_is_rejected(sources, tmp_path, monkeypatch):
    with closing(database(sources["documents"] / "data.db")):
        pass
    original = migration._backup_database

    def changed(source, destination):
        original(source, destination)
        with closing(sqlite3.connect(destination)) as connection:
            connection.execute("UPDATE items SET text='different' WHERE id=1")
            connection.commit()

    monkeypatch.setattr(migration, "_backup_database", changed)
    with pytest.raises(migration.MigrationError) as failure:
        migration.migrate_data(sources, tmp_path / "data")
    assert failure.value.code == "sqlite-mismatch"
    assert not (tmp_path / "data").exists() and not stages(tmp_path)


def test_source_mutation_after_copy_aborts_before_publish(sources, tmp_path, monkeypatch):
    file = sources["documents"] / "content"
    file.write_text("before", "utf-8")
    original = migration._copy_regular

    def changed(source, destination, expected):
        original(source, destination, expected)
        if source == file:
            file.write_text("after", "utf-8")

    monkeypatch.setattr(migration, "_copy_regular", changed)
    with pytest.raises(migration.MigrationError) as failure:
        migration.migrate_data(sources, tmp_path / "data")
    assert failure.value.code == "source-changed"
    assert not (tmp_path / "data").exists() and not stages(tmp_path)


def test_existing_target_and_overlapping_paths_are_refused(sources, tmp_path):
    target = tmp_path / "data"
    target.mkdir()
    (target / "keep.txt").write_text("keep", "utf-8")
    with pytest.raises(migration.MigrationError, match="overwriting"):
        migration.migrate_data(sources, target)
    assert (target / "keep.txt").read_text() == "keep"
    with pytest.raises(migration.MigrationError) as failure:
        migration.migrate_data(sources, sources["documents"] / "nested")
    assert failure.value.code == "overlap"
    duplicate = {**sources, "studio": sources["documents"]}
    with pytest.raises(migration.MigrationError) as failure:
        migration.migrate_data(duplicate, tmp_path / "fresh")
    assert failure.value.code == "overlap"


def test_unchanged_empty_target_is_published_without_merging(sources, tmp_path):
    target = tmp_path / "data"
    target.mkdir()
    migration.migrate_data(sources, target)
    assert {item.name for item in target.iterdir()} == set(migration.ROLES) | {migration.MANIFEST}


def test_orphan_sidecar_is_not_copied_as_an_ordinary_file(sources, tmp_path):
    (sources["search"] / "missing.db-wal").write_bytes(b"not-an-ordinary-file")
    with pytest.raises(migration.MigrationError) as failure:
        migration.migrate_data(sources, tmp_path / "data")
    assert failure.value.code == "orphan-sidecar"
    assert not (tmp_path / "data").exists() and not stages(tmp_path)


def test_archives_are_verified_atomically_and_separate_from_production_roles(sources, tmp_path):
    demo = tmp_path / "demo"
    demo.mkdir()
    with closing(database(demo / "demo.sqlite3")):
        pass
    report_source = tmp_path / "browser-report"
    report_source.mkdir()
    (report_source / "screenshot.png").write_bytes(b"controlled-image-fixture")
    report = migration.migrate_data(
        sources,
        tmp_path / "data",
        archives={
            "demos/from-review/search": demo,
            "reports/browser-evaluations": report_source,
        },
    )
    assert report["roles"]["search"]["databaseCount"] == 0
    assert report["archives"]["demos/from-review/search"]["databaseCount"] == 1
    assert all(item["production"] is False for item in report["archives"].values())
    assert (tmp_path / "data/demos/from-review/search/demo.sqlite3").is_file()
    assert (
        tmp_path / "data/reports/browser-evaluations/screenshot.png"
    ).read_bytes() == b"controlled-image-fixture"


@pytest.mark.parametrize(
    "key",
    [
        "",
        "../escape",
        "/absolute",
        "C:/escape",
        "demos/../escape",
        "documents/demo",
        "demos\\escape",
        "demos/CON",
        "migration-manifest.json",
    ],
)
def test_unsafe_archive_paths_are_refused_before_creating_stage(sources, tmp_path, key):
    with pytest.raises(migration.MigrationError) as failure:
        migration.migrate_data(sources, tmp_path / "data", archives={key: tmp_path})
    assert failure.value.code == "invalid-archive"
    assert not stages(tmp_path)


def test_archive_collision_and_invalid_archive_abort_entire_migration(sources, tmp_path):
    demo = tmp_path / "demo"
    demo.mkdir()
    with pytest.raises(migration.MigrationError) as failure:
        migration.migrate_data(
            sources,
            tmp_path / "data",
            archives={"demos/a": demo, "demos/a/nested": tmp_path / "another"},
        )
    assert failure.value.code == "archive-collision"
    (demo / "bad.db").write_bytes(b"bad database")
    with pytest.raises(migration.MigrationError):
        migration.migrate_data(sources, tmp_path / "data", archives={"demos/a": demo})
    assert not (tmp_path / "data").exists() and not stages(tmp_path)


def test_source_reparse_points_are_rejected(sources, tmp_path, monkeypatch):
    target = sources["documents"] / "link"
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        os.symlink(outside, target, target_is_directory=True)
    except OSError:
        # Windows may not grant symlink privileges. Simulate the precise native
        # FILE_ATTRIBUTE_REPARSE_POINT flag instead of skipping the guard.
        target.mkdir()
        original = migration._reparse
        info = target.lstat()
        monkeypatch.setattr(
            migration,
            "_reparse",
            lambda value: (
                (value.st_dev, value.st_ino) == (info.st_dev, info.st_ino) or original(value)
            ),
        )
    with pytest.raises(migration.MigrationError) as failure:
        migration.migrate_data(sources, tmp_path / "data")
    assert failure.value.code == "unsafe-path"
    assert outside.is_dir() and not (tmp_path / "data").exists()


def test_failed_empty_payload_move_cleans_only_owned_seed(sources, tmp_path, monkeypatch):
    def reject(_source, _destination):
        raise OSError("Controlled empty-directory move failure")

    monkeypatch.setattr(migration, "_publish", reject)
    before = {name: fingerprint(path) for name, path in sources.items()}
    with pytest.raises(OSError, match="Controlled"):
        migration.migrate_data(sources, tmp_path / "data")
    assert not (tmp_path / "data").exists() and not stages(tmp_path)
    assert not list(tmp_path.glob(".migration-payload-*"))
    assert {name: fingerprint(path) for name, path in sources.items()} == before


def windows_dacl(path):
    import ctypes
    from ctypes import wintypes

    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    pointer = ctypes.c_void_p
    advapi.GetNamedSecurityInfoW.argtypes = [
        wintypes.LPWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(pointer),
        ctypes.POINTER(pointer),
        ctypes.POINTER(pointer),
        ctypes.POINTER(pointer),
        ctypes.POINTER(pointer),
    ]
    advapi.GetNamedSecurityInfoW.restype = wintypes.DWORD
    advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW.argtypes = [
        pointer,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(pointer),
        ctypes.POINTER(wintypes.DWORD),
    ]
    advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [pointer]
    kernel.LocalFree.restype = pointer
    descriptor, dacl, output = pointer(), pointer(), pointer()
    result = advapi.GetNamedSecurityInfoW(
        str(path), 1, 4, None, None, ctypes.byref(dacl), None, ctypes.byref(descriptor)
    )
    assert result == 0
    try:
        converted = advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW(
            descriptor, 1, 4, ctypes.byref(output), None
        )
        assert converted
        try:
            return ctypes.wstring_at(output)
        finally:
            kernel.LocalFree(output)
    finally:
        kernel.LocalFree(descriptor)


@pytest.mark.skipif(os.name != "nt", reason="Windows inherited DACL regression")
def test_windows_publication_inherits_the_normal_destination_parent_policy(sources, tmp_path):
    normal = tmp_path / "normal-directory"
    normal.mkdir()
    (normal / "documents").mkdir()
    (normal / "normal-file").write_bytes(b"ordinary creation permissions")
    (normal / "documents" / "content").write_bytes(b"ordinary child permissions")
    (sources["documents"] / "content").write_bytes(b"controlled migration fixture")
    target = tmp_path / "data"
    migration.migrate_data(sources, target)
    assert windows_dacl(target) == windows_dacl(normal)
    assert windows_dacl(target / "documents") == windows_dacl(normal / "documents")
    assert windows_dacl(target / migration.MANIFEST) == windows_dacl(normal / "normal-file")
    assert windows_dacl(target / "documents/content") == windows_dacl(normal / "documents/content")
