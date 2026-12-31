"""Store shared risk dispositions separately from the source document."""

from collections.abc import Iterable
from contextlib import closing
from datetime import date, datetime
from typing import Literal

from lunar_api.common.errors import ServiceError
from lunar_api.common.pdf_text import pdf_file_version
from lunar_api.common.risk_evidence import evidence_id as finding_id
from lunar_api.repositories.documents.risk_events import append_event
from lunar_api.storage.database import DBConnection, PostgresDatabase
from lunar_api.storage.risk_reminders import publish_reminder_change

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
        f"SELECT assignee_id, state, assignee_name, assigned_at FROM {_EXPIRY_TABLES[file_type]} "
        "WHERE document_id=? AND document_version=? AND evidence_id=?",
        key,
    ).fetchone()


def _check_assignment(
    existing, expected_assignee_id: str | None, expected_assigned_at: datetime | None
) -> None:
    # Check both fields under the same write lock. After A -> B -> A the user id
    # alone cannot tell whether the caller saw the current assignment.
    current = (existing[0], existing[3]) if existing is not None else (None, None)
    if current != (expected_assignee_id, expected_assigned_at):
        raise ServiceError(409, "到期事项的分派或处理状态已变化，请刷新 Dashboard。")


class RiskResolutionRepository:
    def __init__(self, database: PostgresDatabase, *, platform_prefix: str | None = None):
        self.database = database
        self._platform_prefix = platform_prefix or database.schema_prefix

    def events(
        self,
        *,
        limit: int,
        local_id: str | None = None,
        version: str | None = None,
        evidence_id: str | None = None,
    ) -> tuple[int, list[dict]]:
        """Limit history to still-published contracts in this owner's namespace."""
        if limit <= 0:
            raise ValueError("Event limit must be positive.")
        conditions = ["(e.file_type='text/html' OR e.pdf_publication=e.document_id)"]
        params = []
        if local_id is not None:
            prefix, _, document_id = local_id.partition(":")
            if prefix not in ("html", "file") or not document_id:
                return 0, []
            conditions.append("e.file_type=? AND e.document_id=?")
            params.extend(("text/html" if prefix == "html" else "application/pdf", document_id))
        if version is not None:
            conditions.append("e.document_version=?")
            params.append(version)
        if evidence_id is not None:
            conditions.append("e.evidence_id=?")
            params.append(evidence_id)
        published = " UNION ALL ".join(
            f"SELECT '{file_type}' AS file_type, document_id FROM ({query}) AS current"
            for file_type, query in _PUBLISHED_CONTRACTS.items()
        )
        with closing(self.database.connect("documents", mapping_rows=True)) as db:
            rows = db.execute(
                f"""
                SELECT e.event_id, e.document_id, e.file_type, e.document_version, e.evidence_id,
                       e.kind, e.action, e.actor_id, e.actor_name, e.occurred_at, e.document_title,
                       e.previous_assignee_id, e.previous_assignee_name, e.assignee_id,
                       e.assignee_name, e.previous_status, count(*) OVER () AS total
                FROM risk_events e JOIN ({published}) AS published USING (file_type, document_id)
                WHERE {" AND ".join(conditions)}
                ORDER BY e.occurred_at DESC, e.event_id DESC
                LIMIT ?
                """,
                (*params, limit),
            )
            items = [dict(row) for row in rows]
        total = items[0]["total"] if items else 0
        for item in items:
            del item["total"]
        return total, items

    def pending_expiry_assignees(
        self,
        *,
        rules_version: int | None = None,
        assigned_to: str | None = None,
        through: date | None = None,
    ) -> list[str]:
        """Use the same evidence check for personal reminders and reassignment alerts."""
        pending = []
        with closing(self.database.connect("documents")) as db:
            for file_type, table in _EXPIRY_TABLES.items():
                published = _PUBLISHED_CONTRACTS[file_type]
                scan_columns, scan_join, params = "", "", ()
                if rules_version is not None:
                    scans = "risk_html_scans" if file_type == "text/html" else "risk_pdf_scans"
                    scan_columns = ", task.evidence_id, finding->>'blockId', finding->>'quote'"
                    scan_join = f"""
                        JOIN {scans} AS scan ON scan.document_id=task.document_id
                            AND scan.source_version=contract.version
                            AND scan.rules_version=? AND scan.readable
                        JOIN LATERAL jsonb_array_elements(scan.findings) AS finding
                            ON finding->>'kind'='contract_expiry'
                    """
                    params = (rules_version,)
                conditions = ["task.state IS NULL"]
                if assigned_to is not None:
                    conditions.append("task.assignee_id=?")
                    params += (assigned_to,)
                if through is not None:
                    conditions.append("task.due_date<=?")
                    params += (through,)
                rows = db.execute(
                    f"""
                    SELECT task.assignee_id, task.document_version, contract.version {scan_columns}
                    FROM {table} AS task
                    JOIN ({published}) AS contract USING (document_id)
                    {scan_join}
                    WHERE {" AND ".join(conditions)}
                    """,
                    params,
                )
                for assignee_id, version, current, *finding in rows:
                    if version != _published_version(file_type, current):
                        continue
                    if finding:
                        identifier, block, quote = finding
                        if identifier != finding_id("contract_expiry", block, quote):
                            continue
                    pending.append(assignee_id)
        return pending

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
                SELECT document_id, document_version, evidence_id,
                       assignee_id, assignee_name, assigned_at, state
                FROM {table}
                JOIN unnest(?::text[], ?::text[], ?::text[])
                    AS requested(document_id, document_version, evidence_id)
                USING (document_id, document_version, evidence_id)
                """,
                (document_ids, versions, evidence_ids),
            )
            return {
                (document_id, version, evidence_id): {
                    "assignee_id": user_id,
                    "assignee_name": name,
                    "assigned_at": assigned_at,
                    "state": state,
                }
                for document_id, version, evidence_id, user_id, name, assigned_at, state in rows
            }

    def expiry_reminder_count(
        self, assignee_id: str, through: date, *, rules_version: int | None = None
    ) -> int:
        return len(
            self.pending_expiry_assignees(
                rules_version=rules_version,
                assigned_to=assignee_id,
                through=through,
            )
        )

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
        expected_assigned_at: datetime | None = None,
        actor_id: str,
        due_date: str,
        actor_name: str | None = None,
        document_title: str | None = None,
        file_type: RiskFileType = "text/html",
    ) -> None:
        key = (document_id, version, evidence_id)
        table = _EXPIRY_TABLES[file_type]
        with closing(self.database.connect("documents")) as db, db:
            existing = _expiry_for_write(db, key, file_type)
            if existing is not None and existing[1] is not None:
                raise ServiceError(409, "该到期事项已处理，请刷新 Dashboard。")
            current = existing[0] if existing is not None else None
            if (
                current == assignee_id
                and expected_assignee_id is None
                and expected_assigned_at is None
            ):
                return  # Idempotent replay of an initial assignment.
            _check_assignment(existing, expected_assignee_id, expected_assigned_at)
            if current == assignee_id:
                return
            assigned_at = db.execute(
                f"""
                INSERT INTO {table} (
                    document_id, document_version, evidence_id,
                    assignee_id, assignee_name, assigned_by, due_date
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (document_id, document_version, evidence_id) DO UPDATE SET
                    assignee_id = EXCLUDED.assignee_id, assignee_name = EXCLUDED.assignee_name,
                    assigned_by = EXCLUDED.assigned_by, assigned_at = EXCLUDED.assigned_at
                RETURNING assigned_at
                """,
                (*key, assignee_id, assignee_name, actor_id, due_date),
            ).fetchone()[0]
            append_event(
                db,
                key,
                file_type=file_type,
                kind="contract_expiry",
                action="assigned" if existing is None else "reassigned",
                actor_id=actor_id,
                actor_name=actor_name,
                document_title=document_title,
                occurred_at=assigned_at,
                previous_assignee_id=current,
                previous_assignee_name=existing[2] if existing is not None else None,
                assignee_id=assignee_id,
                assignee_name=assignee_name,
            )
            publish_reminder_change(db, self._platform_prefix, "assignment")

    def unassign_expiry(
        self,
        document_id: str,
        version: str,
        evidence_id: str,
        *,
        expected_assignee_id: str,
        expected_assigned_at: datetime,
        actor_id: str,
        actor_name: str,
        document_title: str,
        file_type: RiskFileType = "text/html",
    ) -> None:
        key = (document_id, version, evidence_id)
        table = _EXPIRY_TABLES[file_type]
        with closing(self.database.connect("documents")) as db, db:
            db.begin_write()
            _require_current_contract(db, document_id, version, file_type)
            # A later assignment to the same person must survive a stale cancellation.
            deleted = db.execute(
                f"""
                DELETE FROM {table}
                WHERE document_id=? AND document_version=? AND evidence_id=?
                  AND assignee_id=? AND assigned_at=? AND state IS NULL
                RETURNING assignee_id, assignee_name, clock_timestamp()
                """,
                (*key, expected_assignee_id, expected_assigned_at),
            ).fetchone()
            if deleted is None:
                raise ServiceError(409, "到期事项的分派或处理状态已变化，请刷新 Dashboard。")
            append_event(
                db,
                key,
                file_type=file_type,
                kind="contract_expiry",
                action="unassigned",
                actor_id=actor_id,
                actor_name=actor_name,
                document_title=document_title,
                occurred_at=deleted[2],
                previous_assignee_id=deleted[0],
                previous_assignee_name=deleted[1],
            )
            publish_reminder_change(db, self._platform_prefix, "assignment")

    def resolve_expiry(
        self,
        document_id: str,
        version: str,
        evidence_id: str,
        *,
        state: ExpiryState,
        expected_assignee_id: str,
        expected_assigned_at: datetime,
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
            _check_assignment(existing, expected_assignee_id, expected_assigned_at)
            if existing[1] == state:
                return
            if existing[1] is not None:
                raise ServiceError(409, "该到期事项已处理，请刷新 Dashboard。")
            resolved_at = db.execute(
                f"""
                UPDATE {table}
                SET state=?, actor_id=?, actor_name=?, resolved_at=clock_timestamp(),
                    quote=?, document_title=?, due_date=?
                WHERE document_id=? AND document_version=? AND evidence_id=?
                RETURNING resolved_at
                """,
                (state, actor_id, actor_name, quote, document_title, due_date, *key),
            ).fetchone()[0]
            append_event(
                db,
                key,
                file_type=file_type,
                kind="contract_expiry",
                action=state,
                actor_id=actor_id,
                actor_name=actor_name,
                document_title=document_title,
                occurred_at=resolved_at,
                assignee_id=existing[0],
                assignee_name=existing[2],
            )
            publish_reminder_change(db, self._platform_prefix, "resolution")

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
                resolved_at = db.execute(
                    f"INSERT INTO {table} "
                    "(document_id, html_version, evidence_id, state, actor_id, "
                    "quote, document_title, actor_name, resolved_at) "
                    "VALUES(?, ?, ?, ?, ?, ?, ?, ?, clock_timestamp()) RETURNING resolved_at",
                    (*key, state, actor_id, quote, document_title, actor_name),
                ).fetchone()[0]
                append_event(
                    db,
                    key,
                    file_type=file_type,
                    kind="acceptance_payment_review",
                    action=state,
                    actor_id=actor_id,
                    actor_name=actor_name,
                    document_title=document_title,
                    occurred_at=resolved_at,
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
        actor_id: str,
        actor_name: str | None = None,
        document_title: str | None = None,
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
                "RETURNING state, clock_timestamp()",
                (*key, processed_at),
            ).fetchone()
            if deleted is not None:
                append_event(
                    db,
                    key,
                    file_type=file_type,
                    kind="acceptance_payment_review",
                    action="undone",
                    actor_id=actor_id,
                    actor_name=actor_name,
                    document_title=document_title,
                    occurred_at=deleted[1],
                    previous_status=deleted[0],
                )
                return
            existing = db.execute(
                f"SELECT 1 FROM {table} WHERE document_id=? AND html_version=? AND evidence_id=?",
                key,
            ).fetchone()
            if existing is not None:
                raise ServiceError(409, "这条处理记录已变更，请刷新 Dashboard。")
