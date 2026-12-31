"""Authorized Data Bank snapshots delegated to the AI answer engine."""

from lunar_ai.common.search.errors import ServiceError as EngineError
from lunar_ai.services.search.contract_answers import answer_contract_question as engine_answer

from lunar_api.common.blocking import run_blocking
from lunar_api.common.errors import ServiceError
from lunar_api.services.search.answer_evidence import supported_summary, verify_publication


async def answer_contract_question(lookup, company, counterparty, question, complete, *, company_aliases=None, remote=None, validate=None):
    contracts = await run_blocking(lookup, counterparty, company, question=question)
    if remote is not None and len(contracts) <= 1:
        result = await remote("search.contract_answer", {
            "contracts": contracts, "company": company, "counterparty": counterparty,
            "question": question,
            "aliases": company_aliases.as_dict() if company_aliases is not None else {},
        })
    else:
        # Multiple matches only render a deterministic selection list, without model I/O.
        try:
            result = await engine_answer(contracts, company, counterparty,
                question, complete, company_aliases=company_aliases)
        except EngineError as error:
            raise ServiceError(error.status, error.message) from error
    if not await run_blocking(supported_summary, result["summary"], result["sources"], check_conclusion=False):
        raise ServiceError(502, "合同回答的数值与引用原文不符，请重新提问。")
    await verify_publication(result["sources"], contracts, validate)
    return result
