"""Async document-chat adapter; synchronous storage always runs off the event loop."""

import asyncio
import sqlite3

import anyio
from pydantic import ValidationError

from ...documents.schemas.chat_messages import ChatMessageWrite
from ...documents.storage import ReviewCaseNotFound
from ..core.errors import ServiceError
from ..schemas.contracts import validate


class LocalChatStore:
    def __init__(self, store):
        self.store = store

    async def call(self, operation, *args, **kwargs):
        worker = asyncio.create_task(asyncio.to_thread(operation, *args, **kwargs))
        try:
            return await asyncio.shield(worker)
        except asyncio.CancelledError:
            # Cancelling to_thread cannot stop SQLite. Keep the caller's turn
            # lock until its write actually exits, then preserve cancellation.
            with anyio.CancelScope(shield=True):
                await asyncio.gather(worker, return_exceptions=True)
            raise
        except ReviewCaseNotFound:
            raise ServiceError(404, "chat-storage-unavailable", "文档不存在。") from None
        except (sqlite3.Error, OSError, ValueError):
            raise ServiceError(
                503, "chat-storage-unavailable", "聊天记录存储暂不可用，请稍后重试。"
            ) from None

    def message(self, value, document):
        result = validate("chat_message", value, status=502, code="invalid-chat-history")
        if result["review_case_id"] != document:
            raise ServiceError(502, "invalid-chat-history", "聊天记录返回的文档归属无效。")
        return result

    async def list(self, document, before=None):
        items, has_more = await self.call(self.store.list_chat_messages, document, 100, before)
        page = validate(
            "chat_page",
            {"items": items, "has_more": has_more},
            status=502,
            code="invalid-chat-history",
        )
        return {**page, "items": [self.message(item, document) for item in page["items"]]}

    async def get(self, document, message):
        value = await self.call(self.store.get_chat_message, document, message)
        return None if value is None else self.message(value, document)

    async def save(self, document, message, value):
        try:
            body = ChatMessageWrite.model_validate(
                {key: value[key] for key in ("role", "content", "status", "metadata_json")}
            )
        except (KeyError, ValidationError):
            raise ServiceError(400, "invalid-chat-request", "聊天记录格式无效。") from None
        saved = await self.call(
            self.store.save_chat_message, document, message, **body.model_dump()
        )
        return self.message(saved, document)
