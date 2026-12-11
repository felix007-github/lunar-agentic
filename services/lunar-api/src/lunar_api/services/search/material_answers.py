"""Read authorized catalog matches before delegating their evidence projection."""

from lunar_ai.services.search.material_answers import answer_material_lookup as engine_answer
from lunar_api.common.blocking import run_blocking


async def answer_material_lookup(lookup, term: str, *, remote=None) -> dict:
    result = await run_blocking(lookup, term)
    if remote is not None:
        return await remote("search.material_answer", {"matches": result, "term": term})
    return await engine_answer(lambda _term: result, term)
