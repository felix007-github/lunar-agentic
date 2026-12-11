"""Send an authorized immutable document snapshot to the answer engine."""

from dataclasses import asdict

from lunar_ai.services.search.documents import answer_document
from lunar_ai.common.search.errors import ServiceError as EngineError

from lunar_api.common.errors import ServiceError


async def answer_snapshot(document, reference, question, history, memory, complete, *, remote=None):
    if remote is not None:
        result = await remote(
            "search.document_answer",
            {
                "document": asdict(document),
                "attachment": reference,
                "question": question,
                "history": history,
                "memory": memory,
            },
        )
        return result["content"], result["metadata"]
    try:
        return await answer_document(document, reference, question, history, memory, complete)
    except EngineError as error:
        raise ServiceError(error.status, error.message) from error
