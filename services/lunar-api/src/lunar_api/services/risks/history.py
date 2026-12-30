"""Read access-controlled risk events, preserving the version of each recorded action."""

from collections import defaultdict
from datetime import UTC

from lunar_api.common.errors import ServiceError
from lunar_api.repositories.documents.risk_resolutions import RiskResolutionRepository
from lunar_api.repositories.library.contract_index import ContractIndex


def _local_id(row):
    prefix = "html:" if row["file_type"] == "text/html" else "file:"
    return prefix + row["document_id"]


def read_events(
    index: ContractIndex,
    *,
    page: int,
    size: int,
    item_id: str | None = None,
    version: str | None = None,
    evidence_id: str | None = None,
) -> dict:
    catalog = index.catalog
    owner_filter = local_filter = None
    if item_id is not None:
        target = catalog.resolve_identity(item_id)
        if target is None:
            raise ServiceError(404, "找不到这份合同。")
        owner_filter, local_filter = target

    # Each owner has an independent schema. Only the newest page * size rows per
    # schema can contribute to this page, and only visible rows need metadata.
    end = page * size
    total = 0
    candidates = []
    owners = {}
    for owner in catalog._owners(owner_filter):
        library = catalog._library_for(owner, published_only=True)
        if library is None:
            continue
        count, rows = RiskResolutionRepository(library.database).events(
            limit=end, local_id=local_filter, version=version, evidence_id=evidence_id
        )
        if rows:
            owners[owner["id"]] = owner
            candidates.extend((owner["id"], row) for row in rows)
        total += count

    candidates.sort(
        key=lambda pair: (pair[1]["occurred_at"], pair[0], pair[1]["event_id"]), reverse=True
    )
    visible = candidates[end - size : end]
    documents = {}
    selected = defaultdict(set)
    for owner_id, row in visible:
        selected[owner_id].add(_local_id(row))
    for owner_id, keys in selected.items():
        owner = owners[owner_id]
        library = catalog._owner_library(owner_id)
        for key, document in index.published_risk_metadata(owner, library, keys).items():
            if item_id is not None and document["itemId"] != item_id:
                raise ServiceError(409, "合同已变化，请刷新后重试。")
            documents[owner_id, key] = document

    legacy_names = catalog.risk_actor_names(
        {row["actor_id"] for _, row in visible if not row["actor_name"]}
    )
    items = []
    for owner_id, row in visible:
        document = documents[owner_id, _local_id(row)]
        items.append(
            {
                "id": f"{document['itemId']}:{row['event_id']}",
                "itemId": document["itemId"],
                "documentTitle": row["document_title"] or document["title"],
                "version": row["document_version"],
                "currentVersion": row["document_version"] == document["version"],
                "evidenceId": row["evidence_id"],
                "kind": row["kind"],
                "action": row["action"],
                "actorName": row["actor_name"] or legacy_names.get(row["actor_id"]) or "未知账号",
                "occurredAt": row["occurred_at"].astimezone(UTC).isoformat(timespec="microseconds"),
                "previousAssigneeName": row["previous_assignee_name"],
                "assigneeName": row["assignee_name"],
                "previousStatus": row["previous_status"],
            }
        )
    # Audit entries never carry a quote or a jump into a potentially different version.
    if documents:
        index.validate_snapshot(documents.values())
    return {"items": items, "total": total, "page": page, "size": size}
