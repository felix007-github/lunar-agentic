"""Seed historical reference rows without invoking removed ingestion services."""

import hashlib
import json
from contextlib import closing


def reference(identifier, text):
    return {
        "id": identifier,
        "title": "检索资料 " + identifier,
        "jurisdiction": "示例地区",
        "year": 2026,
        "topic": "测试资料",
        "synthetic": False,
        "text": text,
    }


def reference_id(source_id):
    return "reference:" + hashlib.sha256(source_id.encode("utf-8")).hexdigest()


def seed_snapshots(library, rows, *, intake_source=None, modifier=None):
    stamp = "2026-01-01T00:00:00+00:00"
    with closing(library._connect()) as db, db:
        for row in rows:
            metadata = {key: row[key] for key in ("jurisdiction", "year", "topic", "synthetic")}
            metadata["catalogFingerprint"] = "legacy-catalog"
            db.execute(
                "INSERT INTO library_references "
                "(id,source_id,title,content,metadata_json,created_at,updated_at,"
                "intake_source,last_modified_by,last_modified_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?)",
                (
                    reference_id(row["id"]).removeprefix("reference:"),
                    row["id"],
                    row["title"],
                    row["text"],
                    json.dumps(metadata, ensure_ascii=False, sort_keys=True),
                    stamp,
                    stamp,
                    intake_source,
                    modifier,
                    stamp,
                ),
            )


def stored_references(library):
    with closing(library._connect()) as db:
        return [
            dict(row)
            for row in db.execute("SELECT * FROM library_references ORDER BY id").fetchall()
        ]
