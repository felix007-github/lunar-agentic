"""Store shared risk dispositions separately from the source document."""

from collections.abc import Iterable
from contextlib import closing
from datetime import datetime
from typing import Literal

from lunar_api.common.errors import ServiceError
from lunar_api.common.pdf_text import pdf_file_version
from lunar_api.storage.database import DBConnection, PostgresDatabase

RISK_RESOLUTIONS_SCHEMA = """
CREATE TABLE IF NOT EXISTS risk_evidence_resolutions (
    document_id TEXT NOT NULL REFERENCES html_documents(id) ON DELETE CASCADE,
    html_version TEXT NOT NULL,
    evidence_id TEXT NOT NULL CHECK (evidence_id ~ '^[0-9a-f]{32}$'),
    state TEXT NOT NULL CHECK (state IN ('reviewed', 'false_positive')),
    actor_id TEXT NOT NULL,
    resolved_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (document_id, html_version, evidence_id)
);
"""

RISK_RESOLUTION_SNAPSHOTS_SCHEMA = """
ALTER TABLE risk_evidence_resolutions
    ADD COLUMN IF NOT EXISTS quote TEXT,
    ADD COLUMN IF NOT EXISTS document_title TEXT,
    ADD COLUMN IF NOT EXISTS actor_name TEXT;
"""

RISK_PDF_RESOLUTIONS_SCHEMA = """
CREATE TABLE IF NOT EXISTS risk_pdf_resolutions (
    document_id TEXT NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    html_version TEXT NOT NULL,
    evidence_id TEXT NOT NULL CHECK (evidence_id ~ '^[0-9a-f]{32}$'),
    state TEXT NOT NULL CHECK (state IN ('reviewed', 'false_positive')),
    actor_id TEXT NOT NULL,
    resolved_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    quote TEXT,
    document_title TEXT,
    actor_name TEXT,
    PRIMARY KEY (document_id, html_version, evidence_id)
);
"""

type ResolutionKey = tuple[str, str, str]
type ResolutionState = Literal["reviewed", "false_positive"]
type RiskFileType = Literal["text/html", "application/pdf"]

_RESOLUTION_TABLES = {
    "text/html": "risk_evidence_resolutions",
    "application/pdf": "risk_pdf_resolutions",
}

_PUBLISHED_CONTRACTS = {
    "text/html": """
        SELECT document.id AS document_id, document.html_version AS version
        FROM html_documents AS document
        JOIN library_files AS published ON published.file_id = document.html_file_id
        JOIN files AS source ON source.id = document.html_file_id
        WHERE document.document_type = 'contract' AND source.file_type = 'text/html'
        """,
    "application/pdf": """
        SELECT source.id AS document_id, source.id AS version
        FROM files AS source
        JOIN library_files AS published ON published.file_id = source.id
        WHERE published.document_type = 'contract' AND source.file_type = 'application/pdf'
        """,
}


def _require_current_contract(
    db: DBConnection, document_id: str, version: str, file_type: RiskFileType
) -> None:
    published = _PUBLISHED_CONTRACTS[file_type]
    document = db.execute(
        f"SELECT version FROM ({published}) AS contract WHERE document_id = ?",
        (document_id,),
    ).fetchone()
    if document is None:
        raise ServiceError(404, "找不到这份合同的风险依据。")
    current_version = (
        pdf_file_version(document[0]) if file_type == "application/pdf" else document[0]
    )
    if current_version != version:
        raise ServiceError(409, "合同版本已更新，请回到 Dashboard 刷新依据。")


class RiskResolutionRepository:
    def __init__(self, database: PostgresDatabase):
        self.database = database

    def resolved_keys(
        self, keys: Iterable[ResolutionKey], *, file_type: RiskFileType = "text/html"
    ) -> set[ResolutionKey]:
        requested = list(keys)
        if not requested:
            return set()
        table = _RESOLUTION_TABLES[file_type]
        document_ids, versions, evidence_ids = map(list, zip(*requested, strict=True))
        with closing(self.database.connect("documents")) as db:
            return set(
                db.execute(
                    f"""
                    SELECT resolution.document_id, resolution.html_version, resolution.evidence_id
                    FROM {table} AS resolution
                    JOIN unnest(?::text[], ?::text[], ?::text[])
                        AS requested(document_id, html_version, evidence_id)
                    USING (document_id, html_version, evidence_id)
                    """,
                    (document_ids, versions, evidence_ids),
                )
            )

    def processed_for(
        self, document_ids: Iterable[str], *, file_type: RiskFileType = "text/html"
    ) -> list[dict]:
        requested = list(dict.fromkeys(document_ids))
        if not requested:
            return []
        table = _RESOLUTION_TABLES[file_type]
        published = _PUBLISHED_CONTRACTS[file_type]
        with closing(self.database.connect("documents", mapping_rows=True)) as db:
            rows = db.execute(
                f"""
                SELECT resolution.document_id, resolution.html_version, resolution.evidence_id,
                    resolution.state, resolution.actor_id, resolution.resolved_at,
                    resolution.quote, resolution.document_title, resolution.actor_name
                FROM {table} AS resolution
                JOIN ({published}) AS contract USING (document_id)
                WHERE resolution.document_id = ANY(?::text[])
                ORDER BY resolution.resolved_at DESC, resolution.document_id,
                    resolution.html_version, resolution.evidence_id
                """,
                (requested,),
            )
            return [dict(row) for row in rows]

    def resolve(
        self,
        document_id: str,
        version: str,
        evidence_id: str,
        *,
        state: ResolutionState,
        actor_id: str,
        quote: str | None = None,
        document_title: str | None = None,
        actor_name: str | None = None,
        file_type: RiskFileType = "text/html",
    ) -> None:
        key = (document_id, version, evidence_id)
        table = _RESOLUTION_TABLES[file_type]
        with closing(self.database.connect("documents")) as db, db:
            # Serialize against saves, deletes, and another actor handling the same evidence.
            db.begin_write()
            _require_current_contract(db, document_id, version, file_type)

            existing = db.execute(
                f"SELECT state FROM {table} "
                "WHERE document_id=? AND html_version=? AND evidence_id=?",
                key,
            ).fetchone()
            if existing is None:
                db.execute(
                    f"INSERT INTO {table} "
                    "(document_id, html_version, evidence_id, state, actor_id, "
                    "quote, document_title, actor_name, resolved_at) "
                    "VALUES(?, ?, ?, ?, ?, ?, ?, ?, clock_timestamp())",
                    (*key, state, actor_id, quote, document_title, actor_name),
                )
            elif existing[0] != state:
                raise ServiceError(409, "这条待办已处理，请刷新 Dashboard。")

    def undo(
        self,
        document_id: str,
        version: str,
        evidence_id: str,
        *,
        processed_at: datetime,
        file_type: RiskFileType = "text/html",
    ) -> None:
        key = (document_id, version, evidence_id)
        table = _RESOLUTION_TABLES[file_type]
        with closing(self.database.connect("documents")) as db, db:
            db.begin_write()
            _require_current_contract(db, document_id, version, file_type)
            deleted = db.execute(
                f"DELETE FROM {table} "
                "WHERE document_id=? AND html_version=? AND evidence_id=? AND resolved_at=? "
                "RETURNING evidence_id",
                (*key, processed_at),
            ).fetchone()
            if deleted is not None:
                return
            existing = db.execute(
                f"SELECT 1 FROM {table} WHERE document_id=? AND html_version=? AND evidence_id=?",
                key,
            ).fetchone()
            if existing is not None:
                raise ServiceError(409, "这条处理记录已变更，请刷新 Dashboard。")
