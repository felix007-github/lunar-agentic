"""Read authorized catalog matches before delegating their evidence projection."""

from lunar_ai.services.search.material_answers import answer_material_matches
from lunar_api.common.blocking import run_blocking
from lunar_api.services.search.answer_evidence import verify_publication


async def answer_material_lookup(lookup, term: str, *, remote=None, validate=None) -> dict:
    result = await run_blocking(lookup, term)
    if remote is not None:
        answer = await remote("search.material_answer", {"matches": result, "term": term})
    else:
        answer = answer_material_matches(result, term)
    await verify_publication(answer["sources"], result["items"], validate)
    return answer
