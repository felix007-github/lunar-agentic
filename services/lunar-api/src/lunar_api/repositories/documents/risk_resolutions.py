"""Store shared risk dispositions separately from the source document."""

from collections.abc import Iterable
from contextlib import closing
from datetime import date, datetime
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
type ExpiryState = Literal["renewed", "terminated"]
type RiskFileType = Literal["text/html", "application/pdf"]

_RESOLUTION_TABLES = {
    "text/html": "risk_evidence_resolutions",
    "application/pdf": "risk_pdf_resolutions",
}

_EXPIRY_TABLES = {
    "text/html": "risk_html_expiries",
    "application/pdf": "risk_pdf_expiries",
}

# Both file types share the same lifecycle but have distinct document identities.
RISK_EXPIRIES_SCHEMA = "\n".join(
    f"""
    CREATE TABLE IF NOT EXISTS {table} (
        document_id TEXT NOT NULL REFERENCES {source}(id) ON DELETE CASCADE,
        document_version TEXT NOT NULL,
        evidence_id TEXT NOT NULL CHECK (evidence_id ~ '^[0-9a-f]{{32}}$'),
        assignee_id TEXT NOT NULL,
        assignee_name TEXT NOT NULL,
        assigned_by TEXT NOT NULL,
        assigned_at TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),
        state TEXT CHECK (state IN ('renewed', 'terminated')),
        actor_id TEXT,
        actor_name TEXT,
        resolved_at TIMESTAMPTZ,
        quote TEXT,
        document_title TEXT,
        due_date DATE NOT NULL,
        CHECK (num_nonnulls(
            state, actor_id, actor_name, resolved_at, quote, document_title
        ) IN (0, 6)),
        PRIMARY KEY (document_id, document_version, evidence_id)
    );
    CREATE INDEX IF NOT EXISTS {table}_reminders
        ON {table}(assignee_id, due_date) WHERE state IS NULL;
    """
    for table, source in (
        (_EXPIRY_TABLES["text/html"], "html_documents"),
        (_EXPIRY_TABLES["application/pdf"], "files"),
    )
)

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


def _published_version(file_type: RiskFileType, version: str) -> str:
    return pdf_file_version(version) if file_type == "application/pdf" else version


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
    if _published_version(file_type, document[0]) != version:
        raise ServiceError(409, "合同版本已更新，请回到 Dashboard 刷新依据。")


def _expiry_for_write(db: DBConnection, key: ResolutionKey, file_type: RiskFileType):
    db.begin_write()
    _require_current_contract(db, key[0], key[1], file_type)
    return db.execute(
        f"SELECT assignee_id, state FROM {_EXPIRY_TABLES[file_type]} "
        "WHERE document_id=? AND document_version=? AND evidence_id=?",
        key,
    ).fetchone()


class RiskResolutionRepository:
    def __init__(self, database: PostgresDatabase):
        self.database = database

    def expiry_for(
        self, keys: Iterable[ResolutionKey], *, file_type: RiskFileType = "text/html"
    ) -> dict[ResolutionKey, dict]:
        requested = list(keys)
        if not requested:
            return {}
        table = _EXPIRY_TABLES[file_type]
        document_ids, versions, evidence_ids = map(list, zip(*requested, strict=True))
        with closing(self.database.connect("documents")) as db:
            rows = db.execute(
                f"""
                SELECT document_id, document_version, evidence_id, assignee_id, assignee_name, state
                FROM {table}
                JOIN unnest(?::text[], ?::text[], ?::text[])
                    AS requested(document_id, document_version, evidence_id)
                USING (document_id, document_version, evidence_id)
                """,
                (document_ids, versions, evidence_ids),
            )
            return {
                (document_id, version, evidence_id): {
                    "assignee_id": assignee_id,
                    "assignee_name": assignee_name,
                    "state": state,
                }
                for document_id, version, evidence_id, assignee_id, assignee_name, state in rows
            }

    def expiry_reminder_count(self, assignee_id: str, through: date) -> int:
        count = 0
        with closing(self.database.connect("documents")) as db:
            for file_type, table in _EXPIRY_TABLES.items():
                published = _PUBLISHED_CONTRACTS[file_type]
                rows = db.execute(
                    f"""
                    SELECT document_version, contract.version
                    FROM {table}
                    JOIN ({published}) AS contract USING (document_id)
                    WHERE assignee_id=? AND due_date<=? AND state IS NULL
                    """,
                    (assignee_id, through),
                )
                count += sum(
                    assigned == _published_version(file_type, current) for assigned, current in rows
                )
        return count

    def processed_expiries_for(
        self, document_ids: Iterable[str], *, file_type: RiskFileType = "text/html"
    ) -> list[dict]:
        requested = list(dict.fromkeys(document_ids))
        if not requested:
            return []
        table = _EXPIRY_TABLES[file_type]
        published = _PUBLISHED_CONTRACTS[file_type]
        with closing(self.database.connect("documents", mapping_rows=True)) as db:
            rows = db.execute(
                f"""
                SELECT document_id, document_version AS html_version, evidence_id,
                    state, actor_id, resolved_at, quote, document_title, actor_name,
                    assignee_id, assignee_name, due_date
                FROM {table}
                JOIN ({published}) AS contract USING (document_id)
                WHERE document_id = ANY(?::text[]) AND state IS NOT NULL
                ORDER BY resolved_at DESC, document_id, document_version, evidence_id
                """,
                (requested,),
            )
            return [{**dict(row), "due_date": row["due_date"].isoformat()} for row in rows]

    def assign_expiry(
        self,
        document_id: str,
        version: str,
        evidence_id: str,
        *,
        assignee_id: str,
        assignee_name: str,
        expected_assignee_id: str | None,
        actor_id: str,
        due_date: str,
        file_type: RiskFileType = "text/html",
    ) -> None:
        key = (document_id, version, evidence_id)
        table = _EXPIRY_TABLES[file_type]
        with closing(self.database.connect("documents")) as db, db:
            existing = _expiry_for_write(db, key, file_type)
            if existing is not None and existing[1] is not None:
                raise ServiceError(409, "该到期事项已处理，请刷新 Dashboard。")
            current = existing[0] if existing is not None else None
            if current == assignee_id:
                return
            if current != expected_assignee_id:
                raise ServiceError(409, "负责人已变化，请刷新 Dashboard。")
            db.execute(
                f"""
                INSERT INTO {table} (
                    document_id, document_version, evidence_id,
                    assignee_id, assignee_name, assigned_by, due_date
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (document_id, document_version, evidence_id) DO UPDATE SET
                    assignee_id = EXCLUDED.assignee_id, assignee_name = EXCLUDED.assignee_name,
                    assigned_by = EXCLUDED.assigned_by, assigned_at = EXCLUDED.assigned_at
                """,
                (*key, assignee_id, assignee_name, actor_id, due_date),
            )

    def resolve_expiry(
        self,
        document_id: str,
        version: str,
        evidence_id: str,
        *,
        state: ExpiryState,
        expected_assignee_id: str,
        actor_id: str,
        actor_name: str,
        quote: str,
        document_title: str,
        due_date: str,
        file_type: RiskFileType = "text/html",
    ) -> None:
        key = (document_id, version, evidence_id)
        table = _EXPIRY_TABLES[file_type]
        with closing(self.database.connect("documents")) as db, db:
            existing = _expiry_for_write(db, key, file_type)
            if existing is None or existing[0] != expected_assignee_id:
                raise ServiceError(409, "请刷新 Dashboard 并确认到期事项的负责人。")
            if existing[1] == state:
                return
            if existing[1] is not None:
                raise ServiceError(409, "该到期事项已处理，请刷新 Dashboard。")
            db.execute(
                f"""
                UPDATE {table}
                SET state=?, actor_id=?, actor_name=?, resolved_at=clock_timestamp(),
                    quote=?, document_title=?, due_date=?
                WHERE document_id=? AND document_version=? AND evidence_id=?
                """,
                (state, actor_id, actor_name, quote, document_title, due_date, *key),
            )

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
