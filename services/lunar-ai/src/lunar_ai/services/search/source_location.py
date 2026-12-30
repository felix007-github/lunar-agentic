"""Describe where a quoted block occurs in indexed document text."""

import unicodedata

_CONTEXT_LIMIT = 160


def _quote_key(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).split())


def locate_sources(blocks, sources, *, pdf_version: str | None = None):
    normalized_blocks = [_quote_key(block["text"]) for block in blocks]
    matches_by_quote = {}
    located = []
    for source in sources:
        source = source.copy()
        index = source.pop("blockIndex")
        source.pop("blockOffset", None)
        quote = source.pop("locationQuote", None)
        key = _quote_key(quote or source["text"])
        if key not in matches_by_quote:
            matches_by_quote[key] = [
                candidate for candidate, text in enumerate(normalized_blocks) if key in text
            ]
        matches = matches_by_quote[key]
        if index in matches:
            location = {"occurrence": matches.index(index), "matchCount": len(matches)}
            if index > 0:
                location["before"] = blocks[index - 1]["text"][-_CONTEXT_LIMIT:]
            if index + 1 < len(blocks):
                location["after"] = blocks[index + 1]["text"][:_CONTEXT_LIMIT]
            if quote is not None:
                location["quote"] = quote
            source["location"] = location
            # Repeated text can appear on many pages. Use the exact evidence block.
            if pdf_version:
                page = blocks[index].get("page")
                if type(page) is int and page > 0:
                    source.update(page=page, pdfVersion=pdf_version)
        located.append(source)
    return located
