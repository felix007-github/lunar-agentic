"""Durable, owner-local risk projections. Only the current published version is readable."""

from contextlib import closing
from dataclasses import dataclass

from psycopg.types.json import Jsonb

from lunar_api.repositories.documents.risk_resolutions import (
    _EXPIRY_TABLES,
    _PUBLISHED_CONTRACTS,
    _RESOLUTION_TABLES,
    RiskFileType,
    _published_version,
)
from lunar_api.storage.database import PostgresDatabase

_SCAN_TABLES = {
    "text/html": "risk_html_scans",
    "application/pdf": "risk_pdf_scans",
}

# A missing or mismatched row is durable work, even if a process dies between
# committing a document and notifying the worker. Never persist the entire body.
RISK_SCANS_SCHEMA = (
    "\n".join(
        f"""
    CREATE TABLE IF NOT EXISTS {table} (
        document_id TEXT PRIMARY KEY REFERENCES {target} ON DELETE CASCADE,
        source_version TEXT NOT NULL,
        rules_version INTEGER NOT NULL,
        readable BOOLEAN NOT NULL,
        findings JSONB NOT NULL CHECK (jsonb_typeof(findings) = 'array')
    );
    """
        for table, target in (
            (_SCAN_TABLES["text/html"], "html_documents(id)"),
            (_SCAN_TABLES["application/pdf"], "library_files(file_id)"),
        )
    )
    + """
CREATE INDEX IF NOT EXISTS risk_contract_html ON html_documents(id)
    WHERE document_type='contract';
CREATE INDEX IF NOT EXISTS risk_contract_files ON library_files(file_id)
    WHERE document_type='contract';
"""
)


@dataclass(frozen=True)
class ScanTarget:
    file_type: RiskFileType
    document_id: str
    source_version: str

    @property
    def local_id(self):
        prefix = "html:" if self.file_type == "text/html" else "file:"
        return prefix + self.document_id

    @property
    def version(self):
        return _published_version(self.file_type, self.source_version)


def _current(file_type):
    return f"""
        FROM ({_PUBLISHED_CONTRACTS[file_type]}) AS contract
        LEFT JOIN {_SCAN_TABLES[file_type]} AS scan
            ON scan.document_id=contract.document_id
            AND scan.source_version=contract.version AND scan.rules_version=?
    """


class RiskScanRepository:
    def __init__(self, database: PostgresDatabase, rules_version: int):
        self.database = database
        self.rules_version = rules_version

    def missing(self, local_ids: set[str] | None = None) -> list[ScanTarget]:
        targets = []
        with closing(self.database.existing_connection("documents")) as db:
            for file_type in _SCAN_TABLES:
                query = f"""
                    SELECT contract.document_id, contract.version
                    {_current(file_type)} WHERE scan.document_id IS NULL
                """
                params = (self.rules_version,)
                if local_ids is not None:
                    prefix = "html:" if file_type == "text/html" else "file:"
                    ids = [key[len(prefix) :] for key in local_ids if key.startswith(prefix)]
                    if not ids:
                        continue
                    query += " AND contract.document_id = ANY(?::text[])"
                    params += (ids,)
                targets.extend(ScanTarget(file_type, *row) for row in db.execute(query, params))
        return targets

    def publish(self, target: ScanTarget, *, readable: bool, findings: list[dict]) -> bool:
        """Compare and publish under the same write lock as saves and deletion."""
        table = _SCAN_TABLES[target.file_type]
        published = _PUBLISHED_CONTRACTS[target.file_type]
        with closing(self.database.existing_connection("documents")) as db, db:
            db.begin_write()
            result = db.execute(
                f"""
                INSERT INTO {table} (document_id, source_version, rules_version, readable, findings)
                SELECT document_id, version, ?, ?, ? FROM ({published}) AS contract
                WHERE document_id=? AND version=?
                ON CONFLICT (document_id) DO UPDATE SET
                    source_version=excluded.source_version, rules_version=excluded.rules_version,
                    readable=excluded.readable, findings=excluded.findings
                WHERE {table}.rules_version <= excluded.rules_version
                """,
                (
                    self.rules_version,
                    readable,
                    Jsonb(findings),
                    target.document_id,
                    target.source_version,
                ),
            )
            return result.rowcount == 1

    def read(self, *, history: bool) -> tuple[dict, dict[ScanTarget, list]]:
        """Return counts and matching rows only. History includes previous-version resolutions."""
        counts = {"scanned": 0, "unavailable": 0, "pending": 0}
        matches = {}
        with closing(self.database.existing_connection("documents")) as db:
            for file_type in _SCAN_TABLES:
                if history:
                    rows = db.execute(
                        f"""
                        SELECT contract.document_id, contract.version, scan.findings
                        {_current(file_type)}
                        JOIN (
                            SELECT document_id FROM {_RESOLUTION_TABLES[file_type]}
                            UNION SELECT document_id FROM {_EXPIRY_TABLES[file_type]}
                                WHERE state IS NOT NULL
                        ) AS handled ON handled.document_id=contract.document_id
                        """,
                        (self.rules_version,),
                    )
                else:
                    ready, unavailable, pending, rows = db.execute(
                        f"""
                        SELECT count(*) FILTER (WHERE scan.readable),
                            count(*) FILTER (WHERE NOT scan.readable),
                            count(*) FILTER (WHERE scan.document_id IS NULL),
                            jsonb_agg(jsonb_build_array(contract.document_id, contract.version,
                                scan.findings)) FILTER (WHERE scan.findings <> '[]'::jsonb)
                        {_current(file_type)}
                        """,
                        (self.rules_version,),
                    ).fetchone()
                    counts["scanned"] += ready
                    counts["unavailable"] += unavailable
                    counts["pending"] += pending
                for document_id, version, findings in rows or ():
                    matches[ScanTarget(file_type, document_id, version)] = findings or []
        return counts, matches
