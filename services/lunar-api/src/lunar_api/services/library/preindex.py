"""Dispatch current Data Bank versions from committed document changes."""

import asyncio
import logging
import uuid
from contextlib import asynccontextmanager, closing, suppress
from typing import NamedTuple

from lunar_ai.common.search.citations import TABLE_ROW_BLOCK_PREFIX
from lunar_ai.errors import AIServiceError

from lunar_api.common.blocking import run_blocking

_log = logging.getLogger(__name__)
_RECHECK = 5
_RETRY = 30
_RENEW = 20 * 60
_RETRY_COOLDOWN = 15
_INSERT = "INSERT INTO data_bank_preindex (owner_id, local_id, token) VALUES (?,?,?) "
_RESET = "token=excluded.token, due_at=now(), status='queued', revision=NULL"
_SCHEMA = """
CREATE TABLE IF NOT EXISTS data_bank_preindex (
    owner_id TEXT NOT NULL,
    local_id TEXT NOT NULL,
    token TEXT NOT NULL,
    due_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (owner_id, local_id)
);
ALTER TABLE data_bank_preindex ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'queued';
ALTER TABLE data_bank_preindex ADD COLUMN IF NOT EXISTS revision TEXT;
CREATE INDEX IF NOT EXISTS data_bank_preindex_due ON data_bank_preindex (due_at);
"""


class _Progress(NamedTuple):
    status: str
    delay: int | None
    revision: str | None = None


def retrieval_document(document, *, body_only=False):
    eligible = [
        block for block in document["blocks"] if not (body_only and block.get("supplemental"))
    ]
    eligible_ids = {block["id"] for block in eligible}
    rows, replaced = {}, set()
    for block in eligible:
        evidence = block.get("tableEvidence")
        if not evidence or not eligible_ids.issuperset(evidence["cellBlockIds"]):
            continue
        rows[block["id"]] = {
            "id": TABLE_ROW_BLOCK_PREFIX + block["id"],
            "text": evidence["text"],
            "section": block.get("section", ""),
        }
        replaced.update(evidence["cellBlockIds"])
    blocks = []
    for block in eligible:
        identifier = block["id"]
        if identifier in rows:
            blocks.append(rows[identifier])
        elif identifier not in replaced:
            blocks.append(
                {
                    key: value
                    for key, value in block.items()
                    if key not in {"supplemental", "tableEvidence", "page"}
                }
            )
    return {
        key: value for key, value in document.items() if key not in ("pdfVersion", "htmlVersion")
    } | {"blocks": blocks}


class LibraryPreindex:
    def __init__(self, catalog, client):
        self.catalog = catalog
        self.database = catalog.database
        self.client = client
        self.loop = None
        self.wake = None

    def _initialize(self):
        with closing(self.database.connect("search")) as db, db:
            db.executescript(_SCHEMA)
            # Refresh previously warmed versions when the platform itself restarts.
            db.execute(
                "UPDATE data_bank_preindex SET due_at=now() "
                "WHERE due_at > now() + interval '2 minutes' AND due_at < 'infinity'"
            )

    def _enqueue(self, owner_id, local_ids, *, replace=True):
        conflict = "DO UPDATE SET " + _RESET if replace else "DO NOTHING"
        with closing(self.database.connect("search")) as db, db:
            db.executemany(
                _INSERT + "ON CONFLICT (owner_id, local_id) " + conflict,
                [
                    (owner_id, identifier, uuid.uuid4().hex)
                    for identifier in dict.fromkeys(local_ids)
                ],
            )

    def schedule(self, owner_id, local_ids):
        """Called after a successful save. The worker reads the current committed revision."""
        if self.loop is None or not local_ids:
            return
        try:
            self._enqueue(owner_id, local_ids)
            self._notify()
        except Exception as error:
            # The document is already committed and still available to on-demand indexing.
            _log.warning("Could not schedule Data Bank indexing (%s)", type(error).__name__)

    def _notify(self):
        loop = self.loop
        if loop is not None:
            loop.call_soon_threadsafe(self.wake.set)

    def statuses(self, versions):
        if not versions or self.loop is None:
            return {}
        owners, identifiers = map(list, zip(*versions, strict=True))
        with closing(self.database.connect("search")) as db, db:
            rows = {
                (owner, identifier): (status, revision)
                for owner, identifier, status, revision in db.execute(
                    "SELECT job.owner_id, job.local_id, job.status, job.revision "
                    "FROM unnest(?::text[], ?::text[]) AS items(owner_id, local_id) "
                    "JOIN data_bank_preindex AS job USING (owner_id, local_id)",
                    (owners, identifiers),
                )
            }
            result, missing, stale = {}, [], []
            for key, revision in versions.items():
                state = rows.get(key)
                if state is None:
                    missing.append((*key, uuid.uuid4().hex))
                elif state[1] is not None and state[1] != revision:
                    stale.append((uuid.uuid4().hex, *key, state[1]))
                else:
                    result[key] = state[0]
                    continue
                result[key] = "queued"
            if missing:
                db.executemany(_INSERT + "ON CONFLICT DO NOTHING", missing)
            if stale:
                db.executemany(
                    "UPDATE data_bank_preindex SET token=?, due_at=now(), status='queued', "
                    "revision=NULL WHERE owner_id=? AND local_id=? AND revision=?",
                    stale,
                )
        if missing or stale:
            self._notify()
        return result

    def retry_failed(self, owner_id, local_id, revision):
        if self.loop is None:
            return False
        with closing(self.database.connect("search")) as db, db:
            # Keep the AI worker's cooldown while bringing its next attempt forward.
            queued = db.execute(
                "UPDATE data_bank_preindex SET token=?, status='queued', "
                "due_at=LEAST(due_at, now() + ? * interval '1 second') "
                "WHERE owner_id=? AND local_id=? AND status='failed' "
                "AND (revision IS NULL OR revision=?) RETURNING 1",
                (uuid.uuid4().hex, _RETRY_COOLDOWN, owner_id, local_id, revision),
            ).fetchone()
        if queued:
            self._notify()
        return bool(queued)

    def _claim(self):
        with closing(self.database.connect("search")) as db, db:
            return db.execute(
                """WITH next_job AS (
                       SELECT owner_id, local_id FROM data_bank_preindex
                       WHERE due_at <= now() ORDER BY due_at, owner_id, local_id
                       FOR UPDATE SKIP LOCKED LIMIT 1
                   )
                   UPDATE data_bank_preindex AS job
                   SET token=?, due_at=now() + interval '2 minutes'
                   FROM next_job WHERE (job.owner_id, job.local_id) =
                       (next_job.owner_id, next_job.local_id)
                   RETURNING job.owner_id, job.local_id, job.token""",
                (uuid.uuid4().hex,),
            ).fetchone()

    def _finish(self, job, progress):
        # A newer save or another worker's reclaimed lease invalidates this acknowledgement.
        match = " WHERE owner_id=? AND local_id=? AND token=?"
        with closing(self.database.connect("search")) as db, db:
            if progress is None:
                db.execute("DELETE FROM data_bank_preindex" + match, job)
            else:
                db.execute(
                    "UPDATE data_bank_preindex SET status=?, "
                    "due_at=COALESCE(now() + ? * interval '1 second', 'infinity'), "
                    "revision=COALESCE(?, revision)" + match,
                    (*progress, *job),
                )

    async def _dispatch(self, owner_id, local_id):
        if not local_id:
            identifiers = await run_blocking(self.catalog.preindex_items, owner_id)
            if identifiers:
                await run_blocking(self._enqueue, owner_id, identifiers, replace=False)
            return None
        snapshot = await run_blocking(
            self.catalog.contract_index.preindex_snapshot, owner_id, local_id
        )
        if snapshot is None:
            return None
        scope, document = snapshot
        payloads = [retrieval_document(document)]
        if any(block.get("supplemental") for block in document["blocks"]):
            payloads.append(retrieval_document(document, body_only=True))
        progress = []
        revision = document["revision"]
        for payload in payloads:
            if not payload["blocks"]:
                continue
            try:
                response = await self.client.call(
                    "search.library_preindex",
                    {"scope": scope, "libraryScope": scope, "documents": [payload]},
                    enforce_request_limit=True,
                )
            except AIServiceError as error:
                if error.status in (400, 413, 422):
                    _log.warning(
                        "Data Bank version exceeds preindex input limits (%s)", error.status
                    )
                    progress.append(_Progress("failed", None, revision))
                    continue
                raise
            status = response.get("status")
            if status == "deferred":
                status = "queued"
            if status in ("ready", "disabled"):
                progress.append(_Progress(status, _RENEW, revision))
            elif status in ("queued", "building"):
                progress.append(_Progress(status, _RECHECK, revision))
            elif status != "empty":
                progress.append(_Progress("failed", _RETRY, revision))
        if not progress:
            return _Progress("no-text", None, revision)
        order = ("failed", "building", "queued", "disabled", "ready")
        status = min((item.status for item in progress), key=order.index)
        delay = min((item.delay for item in progress if item.delay is not None), default=None)
        return _Progress(status, delay, revision)

    async def _work(self, wake):
        while True:
            try:
                wake.clear()
                job = await run_blocking(self._claim)
                if job is None:
                    with suppress(TimeoutError):
                        await asyncio.wait_for(wake.wait(), _RECHECK)
                    continue
                try:
                    progress = await self._dispatch(*job[:2])
                except Exception as error:
                    _log.warning("Data Bank preindex will retry (%s)", type(error).__name__)
                    progress = _Progress("failed", _RETRY)
                await run_blocking(self._finish, job, progress)
            except Exception as error:
                _log.warning("Data Bank preindex queue unavailable (%s)", type(error).__name__)
                await asyncio.sleep(_RETRY)

    @asynccontextmanager
    async def lifespan(self):
        await run_blocking(self._initialize)
        self.wake = asyncio.Event()
        self.loop = asyncio.get_running_loop()
        task = asyncio.create_task(self._work(self.wake))
        try:
            yield
        finally:
            self.loop = None
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
