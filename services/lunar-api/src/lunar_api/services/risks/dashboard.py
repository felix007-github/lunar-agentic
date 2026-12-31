"""Derive the risk dashboard from published, saved contract text."""

from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Literal
from urllib.parse import urlencode

from lunar_ai.services.search.source_location import locate_sources

from lunar_api.common.errors import ServiceError
from lunar_api.common.risk_evidence import evidence_id as finding_id
from lunar_api.repositories.library.contract_index import ContractIndex
from lunar_api.services.auth.users import can_edit_documents
from lunar_api.services.risks.scanner import RULES_VERSION, evidence

_ORDER = {"overdue": 0, "due_soon": 1, "review": 2, "upcoming": 3}
_CHANGED = "合同版本已更新，请回到 Dashboard 刷新依据。"
_REVIEW_KIND = "acceptance_payment_review"
_EXPIRY_KIND = "contract_expiry"
REMINDER_DAYS = 7


def _findings(document):
    for finding in document["findings"]:
        yield finding_id(finding["kind"], finding["blockId"], finding["quote"]), finding


def _validate(index, documents):
    try:
        index.validate_snapshot(documents)
    except ServiceError as error:
        if error.status == 409:
            raise ServiceError(409, _CHANGED) from error
        raise


def _deadline_status(due_on, today):
    if due_on is None:
        return "review"
    days = (due_on - today).days
    if days < 0:
        return "overdue"
    return "due_soon" if days <= REMINDER_DAYS else "upcoming"


def can_manage_expiry(actor: dict, assignee_id: str | None) -> bool:
    return can_edit_documents(actor) and (
        assignee_id is None or actor["role"] == "admin" or assignee_id == actor["id"]
    )


def _source_url(item_id, evidence_id, version):
    fragment = urlencode({"riskEvidence": evidence_id, "version": version})
    return f"/human-loop/{item_id}#{fragment}"


def read_dashboard(index: ContractIndex, *, today: date) -> dict:
    items = []
    date_reviews = []
    review_items = defaultdict(dict)
    expiry_items = defaultdict(dict)
    coverage, documents = index.contract_scans(RULES_VERSION)
    for document in documents:
        item_id = document["itemId"]
        for evidence_id, finding in _findings(document):
            version = document["version"]
            if finding["kind"] == "contract_expiry_review":
                date_reviews.append(
                    {
                        "documentTitle": document["title"],
                        "quote": finding["quote"],
                        "sourceUrl": _source_url(item_id, evidence_id, version),
                    }
                )
                continue
            expiry = finding["kind"] == _EXPIRY_KIND
            due_on = date.fromisoformat(finding["dueDate"]) if finding["dueDate"] else None
            item = {
                "id": f"{item_id}:{evidence_id}",
                "itemId": item_id,
                "evidenceId": evidence_id,
                "version": version,
                "kind": finding["kind"],
                "title": "合同到期" if expiry else "验收付款待核对",
                "documentTitle": document["title"],
                "summary": (
                    "识别到正文中约定的合同期限终止日期。"
                    if expiry
                    else "正文涉及验收或付款前置条件，请核对实际履行情况及相关材料。"
                ),
                "dueDate": finding["dueDate"],
                "urgency": _deadline_status(due_on, today),
                "evidence": [
                    {
                        "quote": finding["quote"],
                        "sourceUrl": _source_url(item_id, evidence_id, version),
                    }
                ],
            }
            key = (document["documentId"], version, evidence_id)
            grouped = expiry_items if expiry else review_items
            grouped[(document["ownerId"], document["fileType"])][key] = item
    for (owner_id, file_type), candidates in expiry_items.items():
        tasks = index.catalog.risk_resolutions(owner_id).expiry_for(candidates, file_type=file_type)
        for key, item in candidates.items():
            task = tasks.get(key)
            if task and task["state"] is not None:
                continue
            item["assigneeId"] = task["assignee_id"] if task else None
            item["assigneeName"] = task["assignee_name"] if task else None
            item["assignedAt"] = (
                task["assigned_at"].astimezone(UTC).isoformat(timespec="microseconds")
                if task
                else None
            )
            items.append(item)
    for (owner_id, file_type), candidates in review_items.items():
        resolved = index.catalog.risk_resolutions(owner_id).resolved_keys(
            candidates, file_type=file_type
        )
        items.extend(item for key, item in candidates.items() if key not in resolved)
    _validate(index, documents)
    items.sort(key=lambda row: (_ORDER[row["urgency"]], row["dueDate"] or "", row["id"]))
    return {
        "items": items,
        "coverage": coverage,
        **({"dateReviews": date_reviews} if date_reviews else {}),
    }


def _verified_evidence(index, item_id, evidence_id, version):
    document = index.published_contract_document(item_id, version)
    for identifier, risk, block in evidence(document):
        if identifier != evidence_id:
            continue
        result = {
            "quote": risk.quote,
            "section": block["section"],
            "version": document["version"],
        }
        if document["fileType"] == "application/pdf":
            _validate(index, [document])
            return document, risk, {**result, "page": block["page"]}
        (source,) = locate_sources(
            document["blocks"],
            [
                {
                    "blockIndex": risk.block_index,
                    "text": risk.quote,
                    "locationQuote": risk.quote,
                }
            ],
        )
        if "location" in source:
            _validate(index, [document])
            return document, risk, {**result, "location": source["location"]}
    raise ServiceError(404, "找不到这条风险的原文依据，请刷新 Dashboard。")


def read_evidence(index: ContractIndex, item_id: str, evidence_id: str, version: str) -> dict:
    _, _, evidence = _verified_evidence(index, item_id, evidence_id, version)
    return evidence


def _processed_evidence(document, record, kind):
    quote, source_url = record["quote"], None
    item_id, evidence_id, version = (
        document["itemId"],
        record["evidence_id"],
        record["html_version"],
    )
    # Only link a matching, location-checked finding in this exact published version.
    # Opening the link or taking an action still verifies against the original file.
    current = document["byEvidence"].get(evidence_id)
    if version == document["version"] and current and current["kind"] == kind:
        if quote is None or quote == current["quote"]:
            quote = current["quote"]
            source_url = _source_url(item_id, evidence_id, version)
    return [{"quote": quote, "sourceUrl": source_url}] if quote else []


def read_processed(index: ContractIndex) -> dict:
    contracts = defaultdict(dict)
    _, snapshots = index.contract_scans(RULES_VERSION, history=True)
    for document in snapshots:
        document["byEvidence"] = dict(_findings(document))
        contracts[(document["ownerId"], document["fileType"])][document["documentId"]] = document

    records = []
    for (owner_id, file_type), documents in contracts.items():
        repository = index.catalog.risk_resolutions(owner_id)
        for kind, history in (
            (_REVIEW_KIND, repository.processed_for(documents, file_type=file_type)),
            (_EXPIRY_KIND, repository.processed_expiries_for(documents, file_type=file_type)),
        ):
            records.extend((documents[record["document_id"]], record, kind) for record in history)

    legacy_actor_ids = {row["actor_id"] for _, row, _ in records if not row["actor_name"]}
    legacy_actor_names = index.catalog.risk_actor_names(legacy_actor_ids)
    used_documents = {}
    items = []
    for document, record, kind in records:
        item_id = document["itemId"]
        evidence_id, version = record["evidence_id"], record["html_version"]
        used_documents[item_id] = document
        item = {
            "id": f"{item_id}:{version}:{evidence_id}",
            "itemId": item_id,
            "evidenceId": evidence_id,
            "version": version,
            "kind": kind,
            "title": "合同到期" if kind == _EXPIRY_KIND else "验收付款核对",
            "documentTitle": record["document_title"] or document["title"],
            "status": record["state"],
            "actorName": record["actor_name"]
            or legacy_actor_names.get(record["actor_id"])
            or "未知账号",
            "processedAt": record["resolved_at"].astimezone(UTC).isoformat(timespec="microseconds"),
            "evidence": _processed_evidence(document, record, kind),
        }
        if kind == _EXPIRY_KIND:
            item.update(assigneeName=record["assignee_name"], dueDate=record["due_date"])
        items.append(item)
    _validate(index, used_documents.values())
    items.sort(key=lambda item: (item["processedAt"], item["id"]), reverse=True)
    return {"items": items}


def _verified_expiry(index, item_id, evidence_id, version):
    document, risk, evidence = _verified_evidence(index, item_id, evidence_id, version)
    if risk.kind != _EXPIRY_KIND or risk.due_on is None:
        raise ServiceError(404, "找不到可处理的合同到期事项，请刷新 Dashboard。")
    return document, risk.due_on.isoformat(), evidence


def assign_expiry(
    index: ContractIndex,
    item_id: str,
    evidence_id: str,
    version: str,
    *,
    assignee_id: str,
    expected_assignee_id: str | None,
    expected_assigned_at: datetime | None,
    authorized_actor: Callable[[], dict],
) -> None:
    document, due_date, _ = _verified_expiry(index, item_id, evidence_id, version)
    repository = index.catalog.risk_resolutions(document["ownerId"])
    actor = authorized_actor()
    if not can_manage_expiry(actor, expected_assignee_id):
        raise ServiceError(403, "仅当前负责人或管理员可以改派该事项。")
    assignees = index.catalog.risk_assignees(assignee_id)
    if not assignees:
        raise ServiceError(409, "该账号当前无法负责此事项，请重新选择负责人。")
    repository.assign_expiry(
        document["documentId"],
        version,
        evidence_id,
        assignee_id=assignee_id,
        assignee_name=assignees[0]["displayName"],
        expected_assignee_id=expected_assignee_id,
        expected_assigned_at=expected_assigned_at,
        actor_id=actor["id"],
        actor_name=actor["displayName"],
        document_title=document["title"],
        due_date=due_date,
        file_type=document["fileType"],
    )


def unassign_expiry(
    index: ContractIndex,
    item_id: str,
    evidence_id: str,
    version: str,
    *,
    expected_assignee_id: str,
    expected_assigned_at: datetime,
    authorized_actor: Callable[[], dict],
) -> None:
    document, _, _ = _verified_expiry(index, item_id, evidence_id, version)
    repository = index.catalog.risk_resolutions(document["ownerId"])
    actor = authorized_actor()
    if not can_manage_expiry(actor, expected_assignee_id):
        raise ServiceError(403, "仅当前负责人或管理员可以取消该事项的分派。")
    repository.unassign_expiry(
        document["documentId"],
        version,
        evidence_id,
        expected_assignee_id=expected_assignee_id,
        expected_assigned_at=expected_assigned_at,
        actor_id=actor["id"],
        actor_name=actor["displayName"],
        document_title=document["title"],
        file_type=document["fileType"],
    )


def resolve_expiry(
    index: ContractIndex,
    item_id: str,
    evidence_id: str,
    version: str,
    *,
    status: Literal["renewed", "terminated"],
    expected_assignee_id: str,
    expected_assigned_at: datetime,
    authorized_actor: Callable[[], dict],
) -> None:
    document, due_date, evidence = _verified_expiry(index, item_id, evidence_id, version)
    repository = index.catalog.risk_resolutions(document["ownerId"])
    actor = authorized_actor()
    if not can_manage_expiry(actor, expected_assignee_id):
        raise ServiceError(403, "仅当前负责人或管理员可以处理该事项。")
    repository.resolve_expiry(
        document["documentId"],
        version,
        evidence_id,
        state=status,
        expected_assignee_id=expected_assignee_id,
        expected_assigned_at=expected_assigned_at,
        actor_id=actor["id"],
        actor_name=actor["displayName"],
        document_title=document["title"],
        due_date=due_date,
        quote=evidence["quote"],
        file_type=document["fileType"],
    )


def _verified_review(index, item_id, evidence_id, version):
    document, risk, evidence = _verified_evidence(index, item_id, evidence_id, version)
    if risk.kind != _REVIEW_KIND:
        raise ServiceError(404, "找不到可处理的验收付款事项，请刷新 Dashboard。")
    return document, evidence


def resolve_review(
    index: ContractIndex,
    item_id: str,
    evidence_id: str,
    version: str,
    *,
    status: Literal["reviewed", "false_positive"],
    authorized_actor: Callable[[], dict],
) -> None:
    document, evidence = _verified_review(index, item_id, evidence_id, version)
    repository = index.catalog.risk_resolutions(document["ownerId"])
    actor = authorized_actor()
    repository.resolve(
        document["documentId"],
        version,
        evidence_id,
        state=status,
        actor_id=actor["id"],
        quote=evidence["quote"],
        document_title=document["title"],
        actor_name=actor["displayName"],
        file_type=document["fileType"],
    )


def undo_review(
    index: ContractIndex,
    item_id: str,
    evidence_id: str,
    version: str,
    *,
    processed_at: datetime,
    authorized_actor: Callable[[], dict],
) -> None:
    document, _ = _verified_review(index, item_id, evidence_id, version)
    repository = index.catalog.risk_resolutions(document["ownerId"])
    actor = authorized_actor()
    repository.undo(
        document["documentId"],
        version,
        evidence_id,
        processed_at=processed_at,
        actor_id=actor["id"],
        actor_name=actor["displayName"],
        document_title=document["title"],
        file_type=document["fileType"],
    )
