"""Verified, offline directory migration. Never imports the application or edits sources."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import stat
import tempfile
import time
import uuid
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

ROLES = ("documents", "studio", "search", "loop")
MANIFEST = "migration-manifest.json"
SIDECARS = ("-wal", "-shm", "-journal")
SQLITE_HEADER = b"SQLite format 3\x00"
SQLITE_SUFFIXES = {".db", ".sqlite", ".sqlite3"}


class MigrationError(RuntimeError):
    """A bounded failure reason; source rows and underlying exceptions stay private."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _fail(code, message):
    raise MigrationError(code, message) from None


def _encoded(value):
    return json.dumps(
        value, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def _digest(value):
    return hashlib.sha256(_encoded(value)).hexdigest()


def _reparse(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def _guard(path: Path):
    # Inspect the lexical path before resolve() can hide a symlink or junction.
    absolute = Path(os.path.abspath(path.expanduser()))
    for item in (*reversed(absolute.parents), absolute):
        try:
            info = item.lstat()
        except FileNotFoundError:
            continue
        if _reparse(info):
            _fail("unsafe-path", "Migration paths must not contain symlinks or reparse points.")
    return absolute.resolve()


def _identity(path):
    info = path.lstat()
    return info.st_dev, info.st_ino, info.st_ctime_ns


def _metadata(info):
    return {
        "size": info.st_size,
        "mtimeNs": info.st_mtime_ns,
        "ctimeNs": info.st_ctime_ns,
        "mode": info.st_mode,
        "device": info.st_dev,
        "inode": info.st_ino,
    }


def _file_digest(path):
    before = path.lstat()
    if _reparse(before) or not stat.S_ISREG(before.st_mode):
        _fail("unsafe-file", "Only regular files and directories may be migrated.")
    hasher, header = hashlib.sha256(), b""

    def same_handle(info):
        # Windows path-stat and handle-stat expose different ctime semantics.
        # Compare actual file identity/size/mtime here; path ctime is still
        # checked against itself below and in both full source scans.
        actual, expected = _metadata(info), _metadata(before)
        actual.pop("ctimeNs")
        expected.pop("ctimeNs")
        return actual == expected

    with path.open("rb") as stream:
        if not same_handle(os.fstat(stream.fileno())):
            _fail("source-changed", "A file changed while its snapshot was being read.")
        while chunk := stream.read(1024 * 1024):
            if not header:
                header = chunk[:16]
            hasher.update(chunk)
        if not same_handle(os.fstat(stream.fileno())):
            _fail("source-changed", "A file changed while its snapshot was being read.")
    if _metadata(path.lstat()) != _metadata(before):
        _fail("source-changed", "A file changed while its snapshot was being read.")
    return hasher.hexdigest(), header


def _scan(directory):
    result = {}

    def walk(path):
        info = path.lstat()
        if _reparse(info):
            _fail("unsafe-path", "Source trees must not contain symlinks or reparse points.")
        relative = path.relative_to(directory).as_posix()
        if stat.S_ISDIR(info.st_mode):
            result[relative] = {"kind": "directory", **_metadata(info)}
            for child in sorted(path.iterdir(), key=lambda item: item.name):
                walk(child)
        elif stat.S_ISREG(info.st_mode):
            sha256, header = _file_digest(path)
            result[relative] = {
                "kind": "file",
                **_metadata(info),
                "sha256": sha256,
                "sqlite": header == SQLITE_HEADER or path.suffix.lower() in SQLITE_SUFFIXES,
            }
        else:
            _fail("unsafe-file", "Only regular files and directories may be migrated.")

    walk(directory)
    return result


def _quoted(name):
    return '"' + name.replace('"', '""') + '"'


def _cell(value):
    if value is None:
        return ["null"]
    if isinstance(value, bytes):
        return ["blob", value.hex()]
    if isinstance(value, int):
        return ["integer", str(value)]
    if isinstance(value, float):
        return ["real", value.hex()]
    return ["text", value]


def _database_signature(path):
    try:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as database:
            database.execute("PRAGMA query_only=ON")
            database.execute("BEGIN")
            for check in ("quick_check", "integrity_check"):
                if database.execute("PRAGMA " + check).fetchall() != [("ok",)]:
                    _fail("sqlite-integrity", "SQLite integrity verification failed.")
            schema = database.execute(
                "SELECT type,name,tbl_name,sql FROM sqlite_schema ORDER BY type,name,tbl_name"
            ).fetchall()
            metadata = {
                "userVersion": database.execute("PRAGMA user_version").fetchone()[0],
                "applicationId": database.execute("PRAGMA application_id").fetchone()[0],
            }
            tables = []
            for (name,) in database.execute(
                "SELECT name FROM sqlite_schema WHERE type='table' ORDER BY name"
            ).fetchall():
                columns = [
                    row[1]
                    for row in database.execute("PRAGMA table_xinfo(" + _quoted(name) + ")")
                    if row[6] != 1
                ]
                names = {column.lower() for column in columns}
                rowid = next(
                    (alias for alias in ("rowid", "_rowid_", "oid") if alias not in names), None
                )
                if rowid:
                    try:
                        database.execute("SELECT " + rowid + " FROM " + _quoted(name) + " LIMIT 0")
                    except sqlite3.OperationalError:
                        rowid = None
                fields = ([rowid] if rowid else []) + [_quoted(column) for column in columns]
                order = ",".join(
                    "typeof(" + field + ")," + field + " COLLATE BINARY" for field in fields
                )
                query = (
                    "SELECT " + ",".join(fields) + " FROM " + _quoted(name) + " ORDER BY " + order
                )
                hasher, count = hashlib.sha256(), 0
                for row in database.execute(query):
                    encoded = _encoded([_cell(value) for value in row])
                    hasher.update(len(encoded).to_bytes(8, "big"))
                    hasher.update(encoded)
                    count += 1
                tables.append({"name": name, "rowCount": count, "contentHash": hasher.hexdigest()})
            return {
                "schemaHash": _digest({"schema": schema, **metadata}),
                "tables": tables,
                **metadata,
            }
    except MigrationError:
        raise
    except (sqlite3.Error, ValueError, TypeError, UnicodeError):
        _fail("invalid-sqlite", "A SQLite snapshot could not be verified safely.")


def _backup_database(source, destination):
    try:
        with (
            closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as origin,
            closing(sqlite3.connect(destination)) as output,
        ):
            origin.execute("PRAGMA query_only=ON")
            origin.backup(output, pages=256, sleep=0.01)
            # Publish standalone databases; each application can enable WAL on open.
            if output.execute("PRAGMA journal_mode=DELETE").fetchone()[0] != "delete":
                _fail("sqlite-journal", "A SQLite backup could not become a standalone file.")
    except MigrationError:
        raise
    except sqlite3.Error:
        _fail("sqlite-backup", "A SQLite snapshot could not be backed up safely.")


def _copy_regular(source, destination, expected):
    shutil.copy2(source, destination)
    if _file_digest(destination)[0] != expected["sha256"]:
        _fail("copy-mismatch", "Copied file content did not match the source snapshot.")


def _copy_role(source, destination, snapshot, work):
    destination.mkdir(parents=True)
    for relative, record in snapshot.items():
        if record["kind"] == "directory" and relative != ".":
            (destination / relative).mkdir()
    databases = {name for name, value in snapshot.items() if value.get("sqlite")}
    sidecars = set()
    for relative, value in snapshot.items():
        if value["kind"] != "file":
            continue
        suffix = next((suffix for suffix in SIDECARS if relative.endswith(suffix)), None)
        if suffix:
            if relative[: -len(suffix)] not in databases:
                _fail("orphan-sidecar", "A SQLite sidecar has no recognized source database.")
            sidecars.add(relative)
    files = []
    for index, (relative, record) in enumerate(snapshot.items()):
        if record["kind"] != "file" or relative in sidecars:
            continue
        output = destination / relative
        if relative in databases:
            cohort = work / str(index)
            cohort.mkdir(parents=True)
            clone = cohort / Path(relative).name
            # A read-only WAL reader can create/update SHM beside its database.
            # Freeze the complete cohort privately before asking SQLite to open it.
            members = [relative] + [
                relative + suffix for suffix in SIDECARS if relative + suffix in sidecars
            ]
            for member in members:
                copied = cohort / Path(member).name
                _copy_regular(source / member, copied, snapshot[member])
                copied.chmod(copied.stat().st_mode | stat.S_IWUSR)
            expected = _database_signature(clone)
            _backup_database(clone, output)
            actual = _database_signature(output)
            if actual != expected:
                _fail(
                    "sqlite-mismatch",
                    "SQLite schema, row counts or logical content changed in backup.",
                )
            files.append(
                {
                    "path": relative,
                    "kind": "sqlite",
                    "bytes": output.stat().st_size,
                    "sha256": _file_digest(output)[0],
                    **actual,
                }
            )
        else:
            _copy_regular(source / relative, output, record)
            files.append(
                {
                    "path": relative,
                    "kind": "file",
                    "bytes": record["size"],
                    "sha256": record["sha256"],
                }
            )
    return {
        "sourceFingerprint": _digest(snapshot),
        "fileCount": len(files),
        "databaseCount": len(databases),
        "totalBytes": sum(value["bytes"] for value in files),
        "files": files,
        "sqliteSidecars": sorted(sidecars),
    }


def _cleanup(stage, identity, marker):
    if _guard(stage) != stage or _identity(stage)[:2] != identity[:2]:
        _fail(
            "unsafe-stage", "The private staging directory identity changed; cleanup was refused."
        )
    if (stage / ".migration-owner").read_text("ascii") != marker:
        _fail("unsafe-stage", "The private staging ownership marker changed; cleanup was refused.")
    paths = []

    def inspect(path):
        info = path.lstat()
        if _reparse(info):
            _fail("unsafe-stage", "A staging reparse point was found; cleanup was refused.")
        paths.append((path, info))
        if stat.S_ISDIR(info.st_mode):
            for child in path.iterdir():
                inspect(child)

    inspect(stage)
    for path, info in paths:
        path.chmod(info.st_mode | stat.S_IWUSR)
    shutil.rmtree(stage)


def _archive_keys(archives):
    reserved = set(ROLES) | {MANIFEST}
    names = []
    for key in archives:
        if not isinstance(key, str):
            _fail("invalid-archive", "Archive destinations must be safe relative paths.")
        path = PurePosixPath(key)
        invalid = (
            not path.parts
            or path.is_absolute()
            or key != path.as_posix()
            or path.parts[0] in reserved
        )
        for part in path.parts:
            invalid = (
                invalid
                or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", part)
                or part.endswith(".")
            )
            invalid = invalid or part.split(".")[0].upper() in {
                "CON",
                "PRN",
                "AUX",
                "NUL",
                *("COM" + str(n) for n in range(1, 10)),
                *("LPT" + str(n) for n in range(1, 10)),
            }
        if invalid or not path.parts:
            _fail(
                "invalid-archive",
                "Archive destinations must be safe relative paths outside main roles.",
            )
        if any(path.is_relative_to(other) or other.is_relative_to(path) for other in names):
            _fail("archive-collision", "Archive destinations must not overlap each other.")
        names.append(path)


def _publish(payload, destination):
    # Windows scanners can briefly retain handles on newly verified databases.
    # Retry only a sharing/access error; revalidate the destination every time.
    for attempt in range(20):
        if _guard(destination) != destination or destination.exists():
            _fail("target-exists", "The destination changed before atomic publication.")
        try:
            os.rename(payload, destination)
            return
        except PermissionError as error:
            if os.name != "nt" or error.winerror not in (5, 32, 33) or attempt == 19:
                _fail(
                    "publish-failed", "The verified destination could not be published atomically."
                )
            time.sleep(0.05)


def _create_payload(stage, parent):
    # mkdtemp deliberately installs a private ACL on Windows. An ordinary child
    # created inside that stage would retain its private ACL after publication.
    # Create an EMPTY directory under the real destination parent first, then
    # move it into private staging on the same volume before copying any data.
    # The move preserves the parent's normal inherited policy, with no grants.
    seed = parent / (".migration-payload-" + uuid.uuid4().hex)
    if _guard(seed) != seed or stage.parent != parent:
        _fail("unsafe-stage", "The payload escaped the verified destination parent.")
    seed.mkdir()
    identity = _identity(seed)
    payload = stage / "payload"
    try:
        _publish(seed, payload)
    except BaseException:
        if seed.exists():
            if _guard(seed) != seed or _identity(seed)[:2] != identity[:2]:
                _fail("unsafe-stage", "The empty payload identity changed; cleanup was refused.")
            seed.rmdir()  # This engine created it; no source data was copied yet.
        raise
    return payload


def migrate_data(
    sources: dict[str, Path], target: Path, *, archives: dict[str, Path] | None = None
) -> dict:
    """Copy all four stable source trees, verify, then publish one new data root.

    The caller must stop writers and choose the later configuration cutover.
    Existing nonempty destinations, overlaps and reparse points are rejected.
    Sources are only read; SQLite reader side effects stay in private staging.
    """
    if set(sources) != set(ROLES):
        _fail(
            "invalid-roles", "Exactly the documents, studio, search and loop sources are required."
        )
    archives = dict(archives or {})
    _archive_keys(archives)
    roots = {role: _guard(Path(sources[role])) for role in ROLES}
    roots.update({name: _guard(Path(path)) for name, path in archives.items()})
    destination = _guard(Path(target))
    if destination.parent == destination or not destination.parent.is_dir():
        _fail("invalid-target", "The migration target must have an existing directory parent.")
    for role, source in roots.items():
        if not source.is_dir():
            _fail("missing-source", "Every role must point to an existing source directory.")
        if destination.is_relative_to(source) or source.is_relative_to(destination):
            _fail("overlap", "Source and destination directories must not overlap.")
        for other, path in roots.items():
            if other != role and (path.is_relative_to(source) or source.is_relative_to(path)):
                _fail("overlap", "Role source directories must not overlap.")
    empty_target = None
    if destination.exists():
        if not destination.is_dir() or any(destination.iterdir()):
            _fail(
                "target-exists",
                "The target already contains data; overwriting and merging are refused.",
            )
        empty_target = _identity(destination)
    before = {role: _scan(source) for role, source in roots.items()}
    stage = Path(
        tempfile.mkdtemp(prefix="." + destination.name + ".migration-", dir=destination.parent)
    )
    stage = _guard(stage)
    if stage.parent != destination.parent:
        _fail("unsafe-stage", "Staging escaped the verified destination parent.")
    identity, marker = _identity(stage), uuid.uuid4().hex
    (stage / ".migration-owner").write_text(marker, "ascii")
    try:
        payload, work = _create_payload(stage, destination.parent), stage / "sqlite-work"
        work.mkdir()
        copied = {
            name: _copy_role(source, payload / name, before[name], work / str(index))
            for index, (name, source) in enumerate(roots.items())
        }
        after = {role: _scan(source) for role, source in roots.items()}
        if before != after:
            _fail(
                "source-changed",
                "Source data changed during migration; no destination was published.",
            )
        report = {
            "schemaVersion": "lunar-data-migration/v1",
            "migrationId": marker,
            "createdAt": datetime.now(UTC).isoformat(),
            "roles": {role: copied[role] for role in ROLES},
            "archives": {name: {**copied[name], "production": False} for name in archives},
            "targetFingerprint": _digest({name: value["files"] for name, value in copied.items()}),
        }
        (payload / MANIFEST).write_bytes(_encoded(report) + b"\n")
        if _guard(destination) != destination:
            _fail("unsafe-target", "The destination path changed before publication.")
        if destination.exists():
            if (
                empty_target is None
                or _identity(destination) != empty_target
                or any(destination.iterdir())
            ):
                _fail(
                    "target-exists",
                    "The destination changed before publication; publication was refused.",
                )
            destination.rmdir()  # Only the verified, unchanged empty directory.
        _publish(payload, destination)
        return report
    finally:
        _cleanup(stage, identity, marker)
