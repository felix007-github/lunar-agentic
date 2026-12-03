"""Interfaces injected by the application that assembles the Search module."""

from typing import Protocol

from lunar_api.common.documents import DocumentContent


class ConversationCommands(Protocol):
    async def rename(self, identifier: str, title: str) -> dict: ...

    async def delete(self, identifier: str) -> None: ...


class DocumentReader(Protocol):
    async def read(self, conversation_id: str, identifier: str) -> DocumentContent: ...

    def implementation_fingerprint(self) -> str: ...
