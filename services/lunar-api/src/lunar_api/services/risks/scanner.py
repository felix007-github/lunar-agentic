"""Compute risk findings off the request path, independently of Search and model availability."""

import asyncio
import logging
from collections import defaultdict
from contextlib import asynccontextmanager, suppress

from lunar_ai.services.search.source_location import locate_sources

from lunar_api.common.blocking import run_blocking
from lunar_api.common.errors import ServiceError
from lunar_api.common.risk_evidence import evidence_id
from lunar_api.repositories.documents.risk_scans import RiskScanRepository, ScanTarget
from lunar_api.services.risks.rules import detect_contract_risks

_log = logging.getLogger(__name__)
_RECONCILE_SECONDS = 60
# Bump when extraction, rule matching, or the persisted evidence format changes.
RULES_VERSION = 2


def evidence(document):
    blocks = document["blocks"]
    for risk in detect_contract_risks(blocks):
        block = blocks[risk.block_index]
        if not risk.quote or risk.quote not in block["text"] or block.get("supplemental"):
            continue
        yield evidence_id(risk.kind, block["id"], risk.quote), risk, block


def _findings(document):
    matches = list(evidence(document))
    if not matches:
        return []
    if document["fileType"] == "application/pdf":
        valid = [block.get("page", 0) > 0 for _, _, block in matches]
    else:
        locations = locate_sources(
            document["blocks"],
            [{"blockIndex": risk.block_index, "text": risk.quote} for _, risk, _ in matches],
        )
        valid = ["location" in source for source in locations]
    return [
        {
            "kind": risk.kind,
            "blockId": block["id"],
            "quote": risk.quote,
            "dueDate": risk.due_on.isoformat() if risk.due_on is not None else None,
        }
        for (_, risk, block), located in zip(matches, valid, strict=True)
        if located
    ]


class RiskScanner:
    """Coalesce commit notifications. Unfinished work survives restarts as version gaps."""

    def __init__(self, catalog):
        self.catalog = catalog
        self._changes = defaultdict(set)
        self._loop = None

    def schedule(self, owner_id, local_ids):
        loop = self._loop
        if loop is not None and local_ids:
            loop.call_soon_threadsafe(self._notify, owner_id, tuple(local_ids))

    def _notify(self, owner_id, local_ids):
        self._changes[owner_id].update(local_ids)
        self._wake.set()

    def _missing(self, owner, keys):
        library = self.catalog._library_for(owner, published_only=True)
        if library is None:
            return []
        repository = RiskScanRepository(library.database, RULES_VERSION)
        return repository.missing(keys)

    def _scan(self, owner_id, target: ScanTarget):
        item_id = self.catalog.ids.ids_for(owner_id, [target.local_id])[target.local_id]
        index = self.catalog.contract_index
        document = index.published_contract_document(item_id, target.version)
        findings = _findings(document)
        index.validate_snapshot([document])
        library = self.catalog._owner_library(owner_id)
        RiskScanRepository(library.database, RULES_VERSION).publish(
            target, readable=bool(document["blocks"]), findings=findings
        )

    async def _run(self, changes):
        if changes is None:
            owners = await run_blocking(self.catalog._owners)
        else:
            owners = []
            for owner_id in changes:
                owners.extend(await run_blocking(self.catalog._owners, owner_id))
        for owner in owners:
            owner_id = owner["id"]
            keys = changes.get(owner_id) if changes else None
            try:
                # An import reports the whole owner with an empty key.
                targets = await run_blocking(
                    self._missing, owner, keys if keys and "" not in keys else None
                )
            except Exception as error:
                _log.warning("Risk scan discovery will retry (%s)", type(error).__name__)
                continue
            for target in targets:
                try:
                    await run_blocking(self._scan, owner_id, target)
                except Exception as error:
                    if isinstance(error, ServiceError) and error.status in (404, 409):
                        continue  # Deleted, withdrawn or superseded while queued.
                    _log.warning("Contract risk scan will retry (%s)", type(error).__name__)

    async def _work(self):
        reconcile_at = 0
        while True:
            try:
                if self._loop.time() >= reconcile_at:
                    self._changes.clear()
                    self._wake.clear()
                    await self._run(None)
                    reconcile_at = self._loop.time() + _RECONCILE_SECONDS
                else:
                    with suppress(TimeoutError):
                        await asyncio.wait_for(self._wake.wait(), reconcile_at - self._loop.time())
                    if self._changes:
                        changes, self._changes = self._changes, defaultdict(set)
                        self._wake.clear()
                        await self._run(changes)
            except Exception as error:
                _log.warning("Risk scan worker will retry (%s)", type(error).__name__)
                await asyncio.sleep(5)

    @asynccontextmanager
    async def lifespan(self):
        self._wake = asyncio.Event()
        self._loop = asyncio.get_running_loop()
        worker = asyncio.create_task(self._work(), name="contract-risk-scanner")
        try:
            yield
        finally:
            worker.cancel()
            with suppress(asyncio.CancelledError):
                await worker
            self._loop = None
