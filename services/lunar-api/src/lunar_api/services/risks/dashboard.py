"""Derive the risk dashboard from published, saved contract text."""

from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, date, datetime
from hashlib import sha256
from typing import Literal
from urllib.parse import urlencode

from lunar_ai.services.search.source_location import locate_sources

from lunar_api.common.errors import ServiceError
from lunar_api.repositories.library.contract_index import ContractIndex
from lunar_api.services.risks.rules import detect_contract_risks

_ORDER = {"overdue": 0, "due_soon": 1, "review": 2, "upcoming": 3}
_CHANGED = "合同版本已更新，请回到 Dashboard 刷新依据。"
_REVIEW_KIND = "acceptance_payment_review"


def _evidence(document):
    blocks = document["blocks"]
    for risk in detect_contract_risks(blocks):
        block = blocks[risk.block_index]
        if not risk.quote or risk.quote not in block["text"] or block.get("supplemental"):
            continue
        key = "\0".join((risk.kind, block["id"], risk.quote))
        yield sha256(key.encode()).hexdigest()[:32], risk, block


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
    return "due_soon" if days <= 7 else "upcoming"


def _source_url(item_id, evidence_id, version):
    fragment = urlencode({"riskEvidence": evidence_id, "version": version})
    return f"/human-loop/{item_id}#{fragment}"


def read_dashboard(index: ContractIndex, *, today: date) -> dict:
    items = []
    review_items = defaultdict(dict)
    used_documents = []
    scanned = unavailable = 0
    for document in index.published_contract_documents():
        if document is None:
            unavailable += 1
            continue
        scanned += 1
        item_id = document["itemId"]
        findings = list(_evidence(document))
        if findings:
            used_documents.append({"itemId": item_id, "revision": document["revision"]})
        for evidence_id, risk, _ in findings:
            expiry = risk.kind == "contract_expiry"
            version = document["version"]
            item = {
                "id": f"{item_id}:{evidence_id}",
                "itemId": item_id,
                "evidenceId": evidence_id,
                "version": version,
                "kind": risk.kind,
                "title": "合同到期" if expiry else "验收付款待核对",
                "documentTitle": document["title"],
                "summary": (
                    "识别到正文中约定的合同期限终止日期。"
                    if expiry
                    else "正文涉及验收或付款前置条件，请核对实际履行情况及相关材料。"
                ),
                "dueDate": risk.due_on.isoformat() if risk.due_on is not None else None,
                "urgency": _deadline_status(risk.due_on, today),
                "evidence": [
                    {"quote": risk.quote, "sourceUrl": _source_url(item_id, evidence_id, version)}
                ],
            }
            if risk.kind == _REVIEW_KIND:
                key = (document["documentId"], version, evidence_id)
                review_items[(document["ownerId"], document["fileType"])][key] = item
            else:
                items.append(item)
    for (owner_id, file_type), candidates in review_items.items():
        resolved = index.catalog.risk_resolutions(owner_id).resolved_keys(
            candidates, file_type=file_type
        )
        items.extend(item for key, item in candidates.items() if key not in resolved)
    _validate(index, used_documents)
    items.sort(key=lambda row: (_ORDER[row["urgency"]], row["dueDate"] or "", row["id"]))
    return {
        "items": items,
        "coverage": {"scanned": scanned, "unavailable": unavailable},
    }


def _verified_evidence(index, item_id, evidence_id, version):
    document = index.published_contract_document(item_id, version)
    for identifier, risk, block in _evidence(document):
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


def _processed_evidence(index, document, record):
    quote, source_url = record["quote"], None
    item_id, evidence_id, version = (
        document["itemId"],
        record["evidence_id"],
        record["html_version"],
    )
    if version == document["version"]:
        try:
            _, risk, current = _verified_evidence(index, item_id, evidence_id, version)
        except ServiceError as error:
            if error.status not in (404, 409):
                raise
        else:
            if risk.kind == _REVIEW_KIND and (quote is None or quote == current["quote"]):
                quote = current["quote"]
                source_url = _source_url(item_id, evidence_id, version)
    return [{"quote": quote, "sourceUrl": source_url}] if quote else []


def read_processed(index: ContractIndex) -> dict:
    contracts = defaultdict(dict)
    for document in index.published_contract_metadata():
        contracts[(document["ownerId"], document["fileType"])][document["documentId"]] = document

    records = []
    for (owner_id, file_type), documents in contracts.items():
        history = index.catalog.risk_resolutions(owner_id).processed_for(
            documents, file_type=file_type
        )
        records.extend((documents[record["document_id"]], record) for record in history)

    legacy_actor_ids = {record["actor_id"] for _, record in records if not record["actor_name"]}
    legacy_actor_names = index.catalog.risk_actor_names(legacy_actor_ids)
    used_documents = {}
    items = []
    for document, record in records:
        item_id = document["itemId"]
        evidence_id, version = record["evidence_id"], record["html_version"]
        used_documents[item_id] = document
        items.append(
            {
                "id": f"{item_id}:{version}:{evidence_id}",
                "itemId": item_id,
                "evidenceId": evidence_id,
                "version": version,
                "kind": _REVIEW_KIND,
                "title": "验收付款核对",
                "documentTitle": record["document_title"] or document["title"],
                "status": record["state"],
                "actorName": record["actor_name"]
                or legacy_actor_names.get(record["actor_id"])
                or "未知账号",
                "processedAt": record["resolved_at"]
                .astimezone(UTC)
                .isoformat(timespec="microseconds"),
                "evidence": _processed_evidence(index, document, record),
            }
        )
    _validate(index, used_documents.values())
    items.sort(key=lambda item: (item["processedAt"], item["id"]), reverse=True)
    return {"items": items}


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
    authorize: Callable[[], dict],
) -> None:
    document, _ = _verified_review(index, item_id, evidence_id, version)
    repository = index.catalog.risk_resolutions(document["ownerId"])
    authorize()
    repository.undo(
        document["documentId"],
        version,
        evidence_id,
        processed_at=processed_at,
        file_type=document["fileType"],
    )
