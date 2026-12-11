"""Expose attachment text without exposing citation storage or HTML parser objects."""

from lunar_api.common import citation_html as html
from lunar_api.common.blocking import run_blocking
from lunar_api.common.documents import DocumentBlock, DocumentContent
from lunar_api.common.errors import ServiceError
from lunar_api.repositories.citations import repository


class CitationDocumentReader:
    def __init__(self, store: repository.CitationRepository):
        self.store = store

    async def read(self, conversation_id: str, identifier: str) -> DocumentContent:
        return await run_blocking(self._read, conversation_id, identifier)

    def _read(self, conversation_id: str, identifier: str) -> DocumentContent:
        document = self.store.get(identifier)
        if document.get("conversationId") != conversation_id:
            raise ServiceError(404, "当前会话中找不到该附件。")
        blocks = html.index_html(document["html"], include_citations=True).blocks
        return DocumentContent(
            id=document["id"],
            filename=document["filename"],
            revision=document["revision"],
            blocks=tuple(DocumentBlock(block.id, block.text, block.heading) for block in blocks),
        )
