"""Authorized Data Bank snapshots delegated to the AI answer engine."""

from lunar_ai.services.search.contract_answers import (
    _BLOCK_LIMIT as _BLOCK_LIMIT,
    _BODY_LIMIT as _BODY_LIMIT,
    _evidence as _evidence,
    _locate_sources as _locate_sources,
    company_key as company_key,
)
from lunar_ai.services.search.contract_answers import answer_contract_question as engine_answer
from lunar_ai.common.search.errors import ServiceError as EngineError

from lunar_api.common.blocking import run_blocking
from lunar_api.common.errors import ServiceError


async def answer_contract_question(lookup, company, counterparty, question, complete, *, company_aliases=None, remote=None):
    contracts = await run_blocking(lookup, counterparty, company, question=question)
    if remote is not None:
        return await remote("search.contract_answer", {
            "contracts": contracts, "company": company, "counterparty": counterparty,
            "question": question,
            "aliases": company_aliases.as_dict() if company_aliases is not None else {},
        })
    # A caller-supplied model is an explicit in-process test dependency, never an outage fallback.
    try:
        return await engine_answer(lambda *_args, **_kwargs: contracts, company, counterparty,
            question, complete, company_aliases=company_aliases)
    except EngineError as error:
        raise ServiceError(error.status, error.message) from error
