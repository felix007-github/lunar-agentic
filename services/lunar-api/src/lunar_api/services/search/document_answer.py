"""Send an authorized immutable document snapshot to the answer engine."""

from dataclasses import asdict

from lunar_ai.services.search.documents import answer_document
from lunar_ai.common.search.errors import ServiceError as EngineError
from lunar_ai.common.search.evidence_values import has_supported_values

from lunar_api.common.blocking import run_blocking
from lunar_api.common.errors import ServiceError


def _checked_document_answer(document, result):
    content, metadata = result["content"], result["metadata"]
    blocks = {block.id: block for block in document.blocks}
    ids = metadata.get("blockIds")
    if (not isinstance(content, str) or not isinstance(ids, list)
            or any(not isinstance(key, str) or key not in blocks for key in ids)):
        raise ServiceError(502, "文档回答的原文依据无效，请重试。")
    quotes = ({"text": blocks[key].text, "title": document.filename} for key in dict.fromkeys(ids))
    if not has_supported_values(content, quotes):
        raise ServiceError(502, "回答中的关键数值与引用段落不一致，请重新提问。")
    return content, metadata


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
        return await run_blocking(_checked_document_answer, document, result)
    try:
        return await answer_document(document, reference, question, history, memory, complete)
    except EngineError as error:
        raise ServiceError(error.status, error.message) from error
