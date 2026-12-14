"""Authorize a shared Data Bank snapshot and verify every returned source against it."""

import math

from lunar_ai.common.search.errors import ServiceError as EngineError
from lunar_ai.errors import AIServiceError
from lunar_ai.services.search.library_answers import answer_library_question as engine_answer
from lunar_ai.services.search.library_retrieval import DataBankRetrieval, check_snapshot_capacity
from lunar_ai.services.search.source_location import locate_sources

from lunar_api.common.blocking import run_blocking
from lunar_api.common.errors import ServiceError


def _invalid():
    return ServiceError(502, "资料库检索返回的原文依据无效，请重试。")


def _validate_hits(retrieval, documents):
    if not isinstance(retrieval, dict) or retrieval.get("mode") not in ("lexical", "hybrid"):
        raise _invalid()
    hits = retrieval.get("hits")
    if not isinstance(hits, list) or len(hits) > 100:
        raise _invalid()
    by_document = {document["itemId"]: document for document in documents}
    chunks = {}
    for hit in hits:
        if not isinstance(hit, dict):
            raise _invalid()
        document = by_document.get(hit.get("itemId"))
        chunk_id, text = hit.get("chunkId"), hit.get("text")
        block_ids = hit.get("blockIds")
        if (
            document is None
            or hit.get("revision") != document["revision"]
            or hit.get("title") != document["title"]
            or hit.get("documentType") != document.get("documentType")
            or not isinstance(chunk_id, str)
            or not 1 <= len(chunk_id) <= 256
            or chunk_id in chunks
            or not isinstance(text, str)
            or not text.strip()
            or not isinstance(block_ids, list)
            or len(block_ids) != 1
        ):
            raise _invalid()
        block = next((block for block in document["blocks"] if block["id"] == block_ids[0]), None)
        start, end = hit.get("startOffset"), hit.get("endOffset")
        score = hit.get("score")
        if (
            block is None
            or type(start) is not int
            or type(end) is not int
            or not 0 <= start < end <= len(block["text"])
            or block["text"][start:end] != text
            or isinstance(score, bool)
            or not isinstance(score, (int, float))
            or not math.isfinite(score)
        ):
            raise _invalid()
        chunks[chunk_id] = hit
    return chunks


def _sources(result, chunks, documents):
    sources = result.get("sources")
    summary = result.get("summary")
    if not isinstance(sources, list) or not isinstance(summary, dict):
        raise _invalid()
    if (
        not isinstance(summary.get("conclusion"), str)
        or not isinstance(summary.get("limitations"), str)
        or not isinstance(summary.get("points"), list)
    ):
        raise _invalid()
    if not sources:
        # An inference worker's refusal flag is not evidence. Never expose its
        # factual conclusion when no independently checked source accompanies it.
        result["summary"] = {
            "conclusion": "当前资料中没有找到足够的原文依据来回答这个问题。",
            "points": [],
            "limitations": "本轮没有可核验的原文引用，无法据此确认相关事实或认定其不存在。",
        }
        result["evaluation"] = {
            "passed": True,
            "checks": [{"id": "no-unsupported-answer", "passed": True}],
            "abstained": True,
            "semanticFaithfulness": None,
        }
        return []
    by_document = {document["itemId"]: document for document in documents}
    located, seen = [], set()
    for source in sources:
        if not isinstance(source, dict) or not isinstance(source.get("id"), str):
            raise _invalid()
        identifier = source["id"]
        hit = chunks.get(identifier.removeprefix("rag:")) if identifier.startswith("rag:") else None
        if hit is None or identifier in seen:
            raise _invalid()
        document = by_document[hit["itemId"]]
        quote = source.get("text")
        if (
            source.get("itemId") != hit["itemId"]
            or source.get("revision") != hit["revision"]
            or source.get("blockIds") != hit["blockIds"]
            or not isinstance(quote, str)
            or len("".join(quote.split())) < 6
            or quote not in hit["text"]
            or source.get("locationQuote", quote) != quote
        ):
            raise _invalid()
        block_id = hit["blockIds"][0]
        position = next(i for i, block in enumerate(document["blocks"]) if block["id"] == block_id)
        block = document["blocks"][position]
        resolved = locate_sources(
            document["blocks"],
            [
                {
                    "id": identifier,
                    "itemId": document["itemId"],
                    "title": document["title"],
                    "revision": document["revision"],
                    "documentType": document.get("documentType"),
                    "blockIds": [block_id],
                    "blockId": block_id,
                    "blockIndex": position,
                    "section": block.get("section", ""),
                    "text": quote,
                    "locationQuote": quote,
                }
            ],
        )
        if len(resolved) != 1 or not isinstance(resolved[0].get("location"), dict):
            raise _invalid()
        located.extend(resolved)
        seen.add(identifier)
    for point in summary["points"]:
        if (
            not isinstance(point, dict)
            or not isinstance(point.get("text"), str)
            or not isinstance(point.get("citationIds"), list)
            or not point["citationIds"]
            or any(identifier not in seen for identifier in point["citationIds"])
        ):
            raise _invalid()
    return located


async def answer_library_question(snapshot, validate, question, complete, *, remote=None, search_terms=()):
    """Keep authorization and publication checks outside the AI execution service."""
    options = {"search_terms": search_terms} if search_terms else {}
    authorized = await run_blocking(snapshot, question, **options)
    documents = authorized["documents"]
    retrieval_terms = dict.fromkeys((*search_terms, *authorized.get("recovery_terms", ())))
    payload = {
        "scope": authorized["scope"],
        "documents": documents,
        "query": "\n".join((question, *retrieval_terms)),
        "limit": 12,
    }
    try:
        check_snapshot_capacity(
            len(documents), (len(block["text"]) for doc in documents for block in doc["blocks"])
        )
        await run_blocking(validate, documents)
        if remote is not None:
            retrieval = await remote("search.library_retrieve", payload)
        else:
            # Only explicit test/in-process providers use this path. Production
            # requests always execute through the bound, authenticated AI RPC.
            retrieval = await DataBankRetrieval().retrieve(
                payload["scope"], documents, payload["query"], limit=payload["limit"]
            )
        chunks = _validate_hits(retrieval, documents)
        await run_blocking(validate, documents)
        result = (
            await remote("search.library_answer", {"question": question, "retrieval": retrieval})
            if remote is not None
            else await engine_answer(question, retrieval, complete)
        )
    except (EngineError, AIServiceError) as error:
        raise ServiceError(error.status, error.message) from error
    if not isinstance(result, dict):
        raise _invalid()
    sources = _sources(result, chunks, documents)
    # A rename, type change, save or delete during either AI call invalidates
    # the turn rather than publishing a citation for a different current body.
    await run_blocking(validate, documents)
    if authorized.get("prefiltered"):
        result["summary"]["limitations"] += (
            " 本轮根据问题筛选了资料，结果仅覆盖入选资料。"
            "可指定资料 ID 或完整名称继续查找。"
        )
    unreadable = authorized.get("unreadable", [])
    if unreadable:
        result["summary"]["limitations"] += (
            f" 另有 {len(unreadable)} 份资料暂无可读取正文，未纳入全文检索；"
            "可打开原件或补充带文字的 HTML。"
        )
    return {
        **result,
        "sources": sources,
        "retrieval": {
            key: retrieval[key]
            for key in ("mode", "indexId", "namespace", "documentCount", "chunkCount")
            if key in retrieval
        },
    }
