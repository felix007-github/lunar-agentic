"""Internal AI operations; callers provide already-authorized immutable snapshots."""

from types import NoneType

from lunar_ai.common.company_aliases import CompanyAliases
from lunar_ai.errors import AIServiceError
from lunar_ai.runtime.operation import rpc_operation
from lunar_ai.runtime.search.retrieval import (
    preindex_payload,
    retrieval_engine,
    retrieve,
    retrieve_payload,
)
from lunar_ai.services.search.contract_answers import answer_contract_question
from lunar_ai.services.search.documents import answer_document, validate_document_text
from lunar_ai.services.search.library_answers import answer_library_question, validate_retrieval
from lunar_ai.services.search.material_answers import answer_material_matches
from lunar_ai.services.search.planning import plan_messages, validate_plan
from lunar_ai.services.search.snapshots import DocumentBlock, DocumentContent

PLAN_OPTIONS = {
    "has_attachments": bool,
    "material_ids": list,
    "has_previous_material": bool,
    "contract_question": (str, NoneType),
    "material_question": (str, NoneType),
    "contract_company": str,
    "company_aliases": object,
}


def _invalid_request():
    return AIServiceError(422, "invalid-ai-request", "Invalid AI request.")


def _fields(value, /, *, optional=False, **fields):
    if not isinstance(value, dict):
        raise _invalid_request()
    for name, expected in fields.items():
        if optional and name not in value:
            continue
        if name not in value or not isinstance(value[name], expected):
            raise _invalid_request()


def _aliases(payload):
    try:
        return CompanyAliases(payload.get("aliases"))
    except ValueError as error:
        raise _invalid_request() from error


def _evidence_blocks(item):
    _fields(item, optional=True, pdfVersion=str)
    if "pdfVersion" in item and not item["pdfVersion"].strip():
        raise _invalid_request()
    for block in item["blocks"]:
        _fields(block, text=str, section=str)
        if "pdfVersion" in item and (type(block.get("page")) is not int or block["page"] < 1):
            raise _invalid_request()


def _contract_payload(payload, _context):
    _fields(payload, contracts=list, company=str, counterparty=str, question=str)
    contracts = payload["contracts"]
    if len(contracts) == 1:
        contract = contracts[0]
        _fields(contract, optional=True, selectionKind=(str, NoneType))
        if payload["counterparty"] or contract.get("selectionKind") in ("id", "title"):
            _fields(contract, itemId=str, title=str, blocks=list)
            _evidence_blocks(contract)
    else:
        for contract in contracts:
            _fields(contract, itemId=str, title=str)
    return payload, _aliases(payload)


def _document_payload(payload, _context):
    _fields(payload, document=dict, attachment=dict, question=str)
    _fields(payload, optional=True, history=list, memory=dict)
    value = payload["document"]
    _fields(value, id=str, filename=str, revision=(int, str), blocks=list)
    if isinstance(value["revision"], bool):
        raise _invalid_request()
    blocks = []
    for block in value["blocks"]:
        _fields(block, id=str, text=str, heading=bool)
        try:
            blocks.append(DocumentBlock(**block))
        except TypeError as error:
            raise _invalid_request() from error
    document = DocumentContent(value["id"], value["filename"], value["revision"], tuple(blocks))
    validate_document_text(document)
    return payload, document


def _material_payload(payload, _context):
    _fields(payload, matches=dict, term=str)
    matches = payload["matches"]
    _fields(matches, total=int, items=list)
    if type(matches["total"]) is not int or matches["total"] < 0:
        raise _invalid_request()
    for item in matches["items"]:
        _fields(
            item, itemId=str, title=str, documentType=(str, NoneType), matchedBlock=(int, NoneType)
        )
        index = item["matchedBlock"]
        if index is not None:
            _fields(item, blocks=list, matchedTerm=str)
            if type(index) is not int or not 0 <= index < len(item["blocks"]):
                raise _invalid_request()
            _evidence_blocks(item)
    return payload


def _plan_messages_payload(payload, _context):
    _fields(payload, message=str)
    _fields(payload, optional=True, history=list, context=(dict, NoneType))
    return payload


def _library_answer_payload(payload, _context):
    _fields(payload, question=str, retrieval=dict)
    if (
        set(payload) != {"question", "retrieval"}
        or not 1 <= len(payload["question"].strip()) <= 20000
    ):
        raise _invalid_request()
    validate_retrieval(payload["retrieval"])
    return payload


def _plan_payload(payload, _context):
    _fields(payload, value=dict)
    options = payload.get("options", {})
    _fields(options, optional=True, **PLAN_OPTIONS)
    if options.keys() - PLAN_OPTIONS.keys():
        raise _invalid_request()
    return validate_plan(payload["value"], **{**options, "company_aliases": _aliases(payload)})


def register(operations):
    @rpc_operation(_contract_payload)
    async def contract_answer(arguments, context):
        payload, aliases = arguments
        count = 0

        async def complete(messages):
            nonlocal count
            count += 1
            return await context.model("search").complete(messages)

        result = await answer_contract_question(
            payload["contracts"],
            payload["company"],
            payload["counterparty"],
            payload["question"],
            complete,
            company_aliases=aliases,
        )
        return {**result, "_modelCalls": count}

    @rpc_operation(_document_payload)
    async def document_answer(arguments, context):
        payload, document = arguments
        count = 0

        async def complete(messages):
            nonlocal count
            count += 1
            return await context.model("search").complete(messages)

        content, metadata = await answer_document(
            document,
            payload["attachment"],
            payload["question"],
            payload.get("history", []),
            payload.get("memory", {}),
            complete,
        )
        return {"content": content, "metadata": {**metadata, "_modelCalls": count}}

    @rpc_operation(_material_payload)
    async def material_answer(payload, _context):
        return answer_material_matches(payload["matches"], payload["term"])

    @rpc_operation(retrieve_payload)
    async def library_retrieve(payload, context):
        return await retrieve(payload, context)

    @rpc_operation(preindex_payload)
    async def library_preindex(snapshot, context):
        return await retrieval_engine(context).preindex(snapshot)

    @rpc_operation(_library_answer_payload)
    async def library_answer(payload, context):
        calls = 0

        async def complete(messages):
            nonlocal calls
            calls += 1
            return await context.model("search").complete(messages)

        result = await answer_library_question(payload["question"], payload["retrieval"], complete)
        return {**result, "_modelCalls": calls}

    @rpc_operation(_plan_messages_payload)
    async def prepare_plan(payload, context):
        return plan_messages(payload["message"], payload.get("history", []), payload.get("context"))

    @rpc_operation(_plan_payload)
    async def check_plan(plan, context):
        return plan

    operations.update(
        {
            "search.contract_answer": contract_answer,
            "search.document_answer": document_answer,
            "search.material_answer": material_answer,
            "search.library_retrieve": library_retrieve,
            "search.library_preindex": library_preindex,
            "search.library_answer": library_answer,
            "search.plan_messages": prepare_plan,
            "search.validate_plan": check_plan,
        }
    )
