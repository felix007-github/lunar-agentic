"""List Data Bank matches with evidence drawn directly from the catalog."""

import re
from asyncio import to_thread as run_blocking
from bisect import bisect_left

from lunar_ai.common.company_aliases import normalize_company
from lunar_ai.services.search.source_location import locate_sources

_EXCERPT_LIMIT = 500
_MARKDOWN_PUNCTUATION = re.compile(r"([\\`*_{}\[\]<>#+\-.!|~:])")


def _markdown_text(value: str) -> str:
    return _MARKDOWN_PUNCTUATION.sub(r"\\\1", " ".join(value.split()))


def _excerpt(text: str, matched_term: str) -> str:
    if len(text) <= _EXCERPT_LIMIT:
        return text
    position = normalize_company(text).find(matched_term)
    offset = bisect_left(
        range(len(text) + 1), position, key=lambda end: len(normalize_company(text[:end]))
    )
    start = max(0, offset - 100)
    return text[start : start + _EXCERPT_LIMIT].strip()


def _source(item: dict) -> dict:
    index = item["matchedBlock"]
    source = {
        "id": f"material:{item['itemId']}",
        "itemId": item["itemId"],
        "title": item["title"],
        "documentType": item["documentType"],
        "match": "name" if index is None else "body",
    }
    if index is None:
        return {**source, "text": "资料名称或文件名匹配。"}
    blocks = item["blocks"]
    block = blocks[index]
    source.update(
        text=_excerpt(block["text"], item["matchedTerm"]),
        section=block["section"],
        blockIndex=index,
    )
    return locate_sources(blocks, [source])[0]


async def answer_material_lookup(lookup, term: str) -> dict:
    result = await run_blocking(lookup, term)
    total = result["total"]
    sources = [_source(item) for item in result["items"]]
    name = _markdown_text(term)
    if total:
        conclusion = f"Data Bank 中找到 {total} 份与「{name}」匹配的资料。"
        if total > len(sources):
            conclusion += f"以下显示前 {len(sources)} 份。"
    else:
        conclusion = f"在 Data Bank 的资料名称、文件名及可检索正文中，未找到「{name}」。"
    return {
        "total": total,
        "summary": {
            "conclusion": conclusion,
            "points": [
                {"text": _markdown_text(source["title"]), "citationIds": [source["id"]]}
                for source in sources
            ],
            "limitations": "检索覆盖资料名称、文件名及可检索正文。仅有 PDF 的资料按名称和文件名匹配。",  # noqa: E501
        },
        "sources": sources,
    }
