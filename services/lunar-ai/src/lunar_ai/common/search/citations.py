import hashlib

TABLE_ROW_BLOCK_PREFIX = "row:"
EVIDENCE_CHUNK_TEXT_LIMIT = 1200


def is_table_row_block(block_id: str) -> bool:
    return block_id.startswith(TABLE_ROW_BLOCK_PREFIX) and len(block_id) > len(
        TABLE_ROW_BLOCK_PREFIX
    )


def rag_quote_id(chunk_id: str, quote: str, *, first: bool) -> str:
    """Keep the original ID for one quote and distinguish further quotes in the same chunk."""
    identifier = f"rag:{chunk_id}"
    if first:
        return identifier
    digest = hashlib.sha256(quote.encode("utf-8")).hexdigest()[:12]
    return f"{identifier}:{digest}"
