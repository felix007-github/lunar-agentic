"""Append-only risk history in the owning document schema, with no source text."""

from datetime import datetime

from lunar_api.storage.database import DBConnection

# Preserve the audit record on removal. A PDF's file id is content-addressed:
# retiring its publication link prevents an identical re-upload reviving old events.
RISK_EVENTS_SCHEMA = """
CREATE TABLE IF NOT EXISTS risk_events (
    event_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    file_type TEXT NOT NULL CHECK (file_type IN ('text/html', 'application/pdf')),
    document_id TEXT NOT NULL,
    pdf_publication TEXT REFERENCES library_files(file_id) ON DELETE SET NULL,
    document_version TEXT NOT NULL,
    evidence_id TEXT NOT NULL CHECK (evidence_id ~ '^[0-9a-f]{32}$'),
    kind TEXT NOT NULL CHECK (kind IN ('contract_expiry','acceptance_payment_review')),
    action TEXT NOT NULL CHECK (action IN (
        'assigned', 'reassigned', 'assignment_snapshot', 'reviewed', 'false_positive',
        'renewed', 'terminated', 'undone'
    )),
    actor_id TEXT NOT NULL,
    actor_name TEXT,
    occurred_at TIMESTAMPTZ NOT NULL,
    document_title TEXT,
    previous_assignee_id TEXT,
    previous_assignee_name TEXT,
    assignee_id TEXT,
    assignee_name TEXT,
    previous_status TEXT CHECK (previous_status IN ('reviewed','false_positive')),
    CHECK ((action='undone') = (previous_status IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS risk_events_time ON risk_events(occurred_at DESC, event_id DESC);
CREATE INDEX IF NOT EXISTS risk_events_evidence
    ON risk_events(file_type, document_id, document_version, evidence_id,
                   occurred_at DESC, event_id DESC);
CREATE INDEX IF NOT EXISTS risk_events_pdf_publication ON risk_events(pdf_publication)
    WHERE pdf_publication IS NOT NULL;
"""


def _backfill(file_type: str, reviews: str, expiries: str) -> str:
    # Older expiry rows retain only their most recent assignment. Do not
    # attribute a first assignment or a previous assignee without evidence.
    publication = (
        "(SELECT file_id FROM library_files WHERE file_id=document_id)"
        if file_type == "application/pdf"
        else "NULL"
    )
    return f"""
    INSERT INTO risk_events (
        file_type, document_id, pdf_publication, document_version, evidence_id, kind,
        action, actor_id, actor_name, occurred_at, document_title, assignee_id, assignee_name
    )
    SELECT '{file_type}', document_id, {publication}, document_version, evidence_id,
           'contract_expiry', 'assignment_snapshot', assigned_by, NULL, assigned_at,
           NULL, assignee_id, assignee_name
    FROM {expiries}
    UNION ALL
    SELECT '{file_type}', document_id, {publication}, document_version, evidence_id,
           'contract_expiry', state, actor_id, actor_name, resolved_at,
           document_title, assignee_id, assignee_name
    FROM {expiries} WHERE state IS NOT NULL
    UNION ALL
    SELECT '{file_type}', document_id, {publication}, html_version, evidence_id,
           'acceptance_payment_review', state, actor_id, actor_name, resolved_at,
           document_title, NULL, NULL
    FROM {reviews};
    """


RISK_EVENTS_SCHEMA += f"""
DO $backfill$
BEGIN
    IF NOT EXISTS (SELECT FROM risk_events) THEN
        {_backfill("text/html", "risk_evidence_resolutions", "risk_html_expiries")}
        {_backfill("application/pdf", "risk_pdf_resolutions", "risk_pdf_expiries")}
    END IF;
END $backfill$;
"""

RISK_UNASSIGNMENT_SCHEMA = """
ALTER TABLE risk_events
    DROP CONSTRAINT risk_events_action_check,
    ADD CONSTRAINT risk_events_action_check CHECK (action IN (
        'assigned', 'reassigned', 'unassigned', 'assignment_snapshot',
        'reviewed', 'false_positive', 'renewed', 'terminated', 'undone'
    )),
    ADD CONSTRAINT risk_events_unassignment_check CHECK (
        action <> 'unassigned' OR (
            kind = 'contract_expiry'
            AND previous_assignee_id IS NOT NULL AND previous_assignee_name IS NOT NULL
            AND assignee_id IS NULL AND assignee_name IS NULL
        )
    );
"""


def append_event(
    db: DBConnection,
    key: tuple[str, str, str],
    *,
    file_type: str,
    kind: str,
    action: str,
    actor_id: str,
    actor_name: str | None,
    document_title: str | None,
    occurred_at: datetime,
    previous_assignee_id: str | None = None,
    previous_assignee_name: str | None = None,
    assignee_id: str | None = None,
    assignee_name: str | None = None,
    previous_status: str | None = None,
) -> None:
    """Use the caller's write transaction and exact database operation time."""
    db.execute(
        """
        INSERT INTO risk_events (
            document_id, document_version, evidence_id, file_type, pdf_publication,
            kind, action, actor_id, actor_name, occurred_at, document_title,
            previous_assignee_id, previous_assignee_name, assignee_id, assignee_name,
            previous_status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            *key,
            file_type,
            key[0] if file_type == "application/pdf" else None,
            kind,
            action,
            actor_id,
            actor_name,
            occurred_at,
            document_title,
            previous_assignee_id,
            previous_assignee_name,
            assignee_id,
            assignee_name,
            previous_status,
        ),
    )
