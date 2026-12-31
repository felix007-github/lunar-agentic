"""Bind model answers to the authorized Data Bank snapshot before publication."""

from lunar_ai.common.search.evidence_values import has_supported_values

from lunar_api.common.blocking import run_blocking
from lunar_api.common.errors import ServiceError


def supported_summary(summary, sources, *, check_conclusion=True):
    by_id = {source["id"]: source for source in sources}
    if check_conclusion and not has_supported_values(summary["conclusion"], sources):
        return False
    for point in summary["points"]:
        ids = point["citationIds"]
        if not ids or any(key not in by_id for key in ids):
            return False
        if not has_supported_values(point["text"], (by_id[key] for key in ids)):
            return False
    return True


async def verify_publication(sources, documents, validate):
    """Use the server's versions, never version claims returned by the model."""
    if documents and validate is not None:
        await run_blocking(validate, documents)
    by_id = {document["itemId"]: document for document in documents}
    for source in sources:
        document = by_id.get(source.get("itemId"))
        if document is None:
            raise ServiceError(502, "引用与本轮检索资料不匹配，请重新提问。")
        for key in ("htmlVersion", "pdfVersion"):
            if version := document.get(key):
                source[key] = version
            else:
                source.pop(key, None)
