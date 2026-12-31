"""Authorize a shared Data Bank snapshot and verify every returned source against it."""

import math
import re

from lunar_ai.common.search.citations import TABLE_ROW_BLOCK_PREFIX, rag_quote_id
from lunar_ai.common.search.errors import ServiceError as EngineError
from lunar_ai.common.search.payment import is_focused_spoken_payment
from lunar_ai.errors import AIServiceError
from lunar_ai.services.search.library_answers import answer_library_question as engine_answer
from lunar_ai.services.search.library_retrieval import DataBankRetrieval, check_snapshot_capacity
from lunar_ai.services.search.source_location import locate_sources

from lunar_api.common.blocking import run_blocking
from lunar_api.common.errors import ServiceError
from lunar_api.services.search.answer_evidence import supported_summary, verify_publication
from lunar_api.services.library.preindex import retrieval_document

_ORIGINAL_TEXT = re.compile(
    r"原文|正文|原句|逐字|\b(?:verbatim|direct quot(?:e|es|ation|ations))\b|"
    r"\b(?:original|exact) (?:wording|text|sentence|sentences|passage|passages)\b",
    re.IGNORECASE,
)


class _InvalidEvidence(ServiceError):
    pass


def _invalid():
    return _InvalidEvidence(502, "资料库检索返回的原文依据无效，请重试。")


def _model_call_count(result):
    calls = result.get("_modelCalls", 0)
    return calls if type(calls) is int and calls >= 0 else 0


def _validate_hits(retrieval, documents):
    if not isinstance(retrieval, dict) or retrieval.get("mode") not in (
        "lexical",
        "hybrid",
        "pageindex",
    ):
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


def _locate_quote(document, hit, identifier, quote):
    block_id = hit["blockIds"][0]
    anchor_id = block_id.removeprefix(TABLE_ROW_BLOCK_PREFIX)
    blocks = document["blocks"]
    position = next((i for i, block in enumerate(blocks) if block["id"] == anchor_id), None)
    if position is None:
        raise _invalid()
    anchor = blocks[position]
    block_ids, location_quote = [anchor_id], quote
    if anchor_id != block_id:
        # The displayed evidence is the complete row. Its navigation target is
        # an original cell, because the column labels are from the table header.
        row = anchor.get("tableEvidence")
        if not row or row["text"] != hit["text"]:
            raise _invalid()
        block_ids, quote, location_quote = row["cellBlockIds"], row["text"], anchor["text"]
    (resolved,) = locate_sources(
        blocks,
        [
            {
                "id": identifier,
                "itemId": document["itemId"],
                "title": document["title"],
                "revision": document["revision"],
                "documentType": document.get("documentType"),
                "blockIds": block_ids,
                "blockId": anchor_id,
                "blockIndex": position,
                "section": anchor.get("section", ""),
                "text": quote,
                "locationQuote": location_quote,
            }
        ],
        pdf_version=document.get("pdfVersion"),
    )
    if not isinstance(resolved.get("location"), dict) or (
        "pdfVersion" in document and "page" not in resolved
    ):
        raise _invalid()
    return resolved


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
    located, seen_ids, seen_chunks, seen_quotes = [], set(), set(), set()
    for source in sources:
        if not isinstance(source, dict) or not isinstance(source.get("id"), str):
            raise _invalid()
        identifier = source["id"]
        if not identifier.startswith("rag:") or identifier in seen_ids:
            raise _invalid()
        chunk_id = identifier.removeprefix("rag:")
        if chunk_id not in chunks:
            chunk_id = chunk_id.rpartition(":")[0]
        hit = chunks.get(chunk_id)
        if hit is None:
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
            or (chunk_id, quote) in seen_quotes
            or identifier != rag_quote_id(chunk_id, quote, first=chunk_id not in seen_chunks)
        ):
            raise _invalid()
        located.append(_locate_quote(document, hit, identifier, quote))
        seen_ids.add(identifier)
        seen_chunks.add(chunk_id)
        seen_quotes.add((chunk_id, quote))
    for point in summary["points"]:
        if (
            not isinstance(point, dict)
            or not isinstance(point.get("text"), str)
            or not isinstance(point.get("citationIds"), list)
            or not point["citationIds"]
            or any(identifier not in seen_ids for identifier in point["citationIds"])
        ):
            raise _invalid()
    if not supported_summary(summary, located):
        raise _invalid()
    return located


async def answer_library_question(
    snapshot, validate, question, complete, *, remote=None, search_terms=(), on_retrieval=None
):
    """Keep authorization and publication checks outside the AI execution service."""
    options = {"search_terms": search_terms} if search_terms else {}
    authorized = await run_blocking(snapshot, question, **options)
    documents = authorized["documents"]
    if authorized.get("selection") == "scope" and not documents:
        return {
            "summary": {
                "conclusion": "选中的资料没有可读取的正文，无法依据它回答。",
                "points": [],
                "limitations": "可查看原件，或选择一份包含可读取正文的资料。",
            },
            "sources": [],
            "evaluation": {
                "passed": True,
                "checks": [{"id": "evidence-required", "passed": True}],
                "abstained": True,
                "semanticFaithfulness": None,
            },
        }
    body_only = bool(_ORIGINAL_TEXT.search(question))
    # Keep the full authorized blocks for citation occurrence and adjacent text.
    # Retrieval receives only the eligible text within the same candidate set.
    retrieval_documents = [
        retrieval_document(document, body_only=body_only) for document in documents
    ]
    selected_terms = authorized.get("query_terms", search_terms)
    retrieval_terms = dict.fromkeys((*selected_terms, *authorized.get("recovery_terms", ())))
    payload = {
        "scope": authorized["scope"],
        "documents": retrieval_documents,
        "query": "\n".join((question, *retrieval_terms)),
        "limit": 12,
    }
    library_scope = authorized.get("library_scope")
    if library_scope is not None:
        payload["libraryScope"] = library_scope
    lexical_evidence_terms = authorized.get("lexical_evidence_terms", [])
    if lexical_evidence_terms:
        payload["lexicalEvidenceTerms"] = lexical_evidence_terms
    payment_section_recovery = is_focused_spoken_payment(question)
    if payment_section_recovery:
        payload["paymentSectionRecovery"] = True

    model_calls = 0
    retrieval_metadata = {}

    async def checked_answer(retrieval, *, fallback_reason=None):
        nonlocal model_calls, retrieval_metadata
        chunks = _validate_hits(retrieval, retrieval_documents)
        model_calls += _model_call_count(retrieval)
        await run_blocking(validate, documents)
        retrieval_metadata = {
            key: retrieval[key]
            for key in (
                "mode",
                "indexId",
                "namespace",
                "documentCount",
                "chunkCount",
                "fallbackReason",
                "vectorCoverage",
                "vectorFallbackReason",
            )
            if key in retrieval
        }
        if fallback_reason is not None:
            if retrieval["mode"] == "lexical" and "fallbackReason" in retrieval_metadata:
                retrieval_metadata["vectorFallbackReason"] = retrieval_metadata["fallbackReason"]
            retrieval_metadata["fallbackReason"] = fallback_reason
        if on_retrieval is not None:
            on_retrieval(retrieval_metadata)
        can_fallback = remote is not None and retrieval["mode"] == "pageindex"
        try:
            result = (
                await remote(
                    "search.library_answer", {"question": question, "retrieval": retrieval}
                )
                if remote is not None
                else await engine_answer(question, retrieval, complete)
            )
        except AIServiceError as error:
            if not can_fallback or error.status != 502 or error.code != "invalid-library-answer":
                raise
            # This error is raised only after a model call failed answer validation.
            model_calls += 1
            return None, []
        if not isinstance(result, dict):
            raise _invalid()
        model_calls += _model_call_count(result)
        try:
            return result, await run_blocking(_sources, result, chunks, documents)
        except _InvalidEvidence:
            if not can_fallback:
                raise
            return None, []

    try:
        check_snapshot_capacity(
            len(retrieval_documents),
            (len(block["text"]) for doc in retrieval_documents for block in doc["blocks"]),
        )
        await run_blocking(validate, documents)
        if remote is not None:
            retrieval = await remote("search.library_retrieve", payload)
        else:
            # Only explicit test/in-process providers use this path. Production
            # requests always execute through the bound, authenticated AI RPC.
            retrieval = await DataBankRetrieval().retrieve(
                payload["scope"],
                retrieval_documents,
                payload["query"],
                limit=payload["limit"],
                payment_section_recovery=payment_section_recovery,
                library_scope=library_scope,
                lexical_evidence_terms=lexical_evidence_terms,
            )
        result, sources = await checked_answer(retrieval)
        if remote is not None and retrieval["mode"] == "pageindex" and not sources:
            # Revalidate before reusing the same authorized candidates on the mixed path.
            await run_blocking(validate, documents)
            retrieval = await remote("search.library_retrieve", {**payload, "strategy": "hybrid"})
            if isinstance(retrieval, dict) and retrieval.get("mode") == "pageindex":
                raise _invalid()
            result, sources = await checked_answer(
                retrieval, fallback_reason="pageindex_no_verified_answer"
            )
    except (EngineError, AIServiceError) as error:
        raise ServiceError(error.status, error.message) from error
    # A rename, type change, save or delete during either AI call invalidates
    # the turn rather than publishing a citation for a different current body.
    await verify_publication(sources, documents, validate)
    if authorized.get("prefiltered"):
        result["summary"]["limitations"] += (
            " 本轮根据问题筛选了资料，结果仅覆盖入选资料。可指定资料 ID 或完整名称继续查找。"
        )
    unreadable = authorized.get("unreadable", [])
    if unreadable:
        result["summary"]["limitations"] += (
            f" 另有 {len(unreadable)} 份资料暂无可读取正文，未纳入全文检索；"
            "可打开原件或补充带文字的 PDF 或 HTML。"
        )
    return {
        **result,
        "_modelCalls": model_calls,
        "sources": sources,
        "retrieval": retrieval_metadata,
    }
