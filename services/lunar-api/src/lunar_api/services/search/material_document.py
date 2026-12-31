"""Read an authorized Data Bank item and answer against its current text."""

import hashlib

from lunar_ai.services.search.source_location import locate_sources

from lunar_api.common import citation_html
from lunar_api.common.blocking import run_blocking
from lunar_api.common.documents import DocumentBlock, DocumentContent
from lunar_api.common.errors import ServiceError
from lunar_api.services.search.answer_evidence import verify_publication
from lunar_api.services.search.document_answer import answer_snapshot


def _read_document(read_detail, item_id):
    detail = read_detail(item_id)
    item, content = detail["item"], detail["content"]
    if item["id"] != item_id:
        raise ServiceError(404, "当前找不到这份资料。")
    if not content or not content.strip():
        return item, None

    file_type = item["fileType"]
    if file_type == "text/html":
        try:
            index = citation_html.index_html(content, include_citations=True)
        except ServiceError as error:
            if error.status == 400:
                return item, None
            raise
        blocks = tuple(DocumentBlock(block.id, block.text, block.heading) for block in index.blocks)
    elif file_type == "text/plain":
        paragraphs = [line.strip() for line in content.splitlines() if line.strip()]
        if len(paragraphs) > 6000 or sum(map(len, paragraphs)) > citation_html.MAX_TEXT:
            raise ServiceError(413, "资料正文过长，当前最多支持 120000 字符。")
        blocks = tuple(
            DocumentBlock(f"b{number:06}", text, False)
            for number, text in enumerate(paragraphs, 1)
        )
    else:
        return item, None

    revision = item.get("htmlVersion") or hashlib.sha256(content.encode("utf-8")).hexdigest()
    return item, DocumentContent(item_id, item["filename"], revision, blocks) if blocks else None


def _source_quotes(item, document, block_ids):
    section = ""
    blocks = []
    positions = {}
    for index, block in enumerate(document.blocks):
        if block.heading:
            section = block.text
        positions[block.id] = index
        blocks.append({"text": block.text, "section": section})
    if any(block_id not in positions for block_id in block_ids):
        raise ServiceError(502, "文档回答的原文依据无效，请重试。")
    return locate_sources(
        blocks,
        [
            {
                "id": block_id,
                "itemId": item["id"],
                "title": item["title"],
                "documentType": item.get("documentType"),
                "blockIndex": positions[block_id],
                **blocks[positions[block_id]],
            }
            for block_id in dict.fromkeys(block_ids)
        ],
    )


async def answer_material_document(
    read_detail, item_id, question, history, memory, complete, *, remote=None, query_library=None,
    validate=None,
) -> dict:
    item, document = await run_blocking(_read_document, read_detail, item_id)
    reference = {"kind": "library", "id": item_id, "title": item["title"]}
    if item.get("fileType") == "application/pdf" and query_library is not None:
        # PDF detail contains metadata only. The scoped snapshot owns page text and version checks.
        result = await query_library(item_id)
        result["materialContext"] = reference
        if sources := result["sources"]:
            result["documentContext"] = {
                "revision": sources[0]["revision"],
                "blockIds": list(dict.fromkeys(source["blockId"] for source in sources)),
            }
        return result
    if document is None:
        return {
            "summary": {
                "conclusion": "这份资料没有可读取的正文。可以打开原件，或上传带文字的 PDF 或 HTML。",
                "points": [],
                "limitations": "纯图片和加密 PDF 无法提取正文。",
            },
            "sources": [],
            "materialContext": reference,
        }

    content, evidence = await answer_snapshot(
        document, reference, question, history, memory, complete, remote=remote,
    )
    sources = await run_blocking(_source_quotes, item, document, evidence["blockIds"])
    if not item.get("revision") or validate is None:
        # Standalone readers without the catalog still have to prove the document is current.
        current, latest = await run_blocking(_read_document, read_detail, item_id)
        if latest != document or current != item:
            raise ServiceError(409, "引用资料已变化或删除，请重新提问。")
        validate = None
    await verify_publication(sources, [{**item, "itemId": item_id}], validate)
    return {
        "summary": {
            "conclusion": content if sources else "这份资料中没有找到足够的原文依据来回答这个问题。",
            "points": [],
            "limitations": "本轮以 Data Bank 中读取到的文书正文为依据。",
        },
        "sources": sources,
        "materialContext": reference,
        "documentContext": {"revision": document.revision, "blockIds": evidence["blockIds"]},
        "_modelCalls": evidence.get("_modelCalls", 0),
    }
