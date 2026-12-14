"""Async document-chat adapter; synchronous storage always runs off the event loop."""

from pydantic import ValidationError

from lunar_api.common.blocking import run_blocking
from lunar_api.common.studio.errors import ServiceError
from lunar_api.repositories.documents.store import HtmlDocumentNotFound
from lunar_api.schemas.documents.chat import ChatMessageWrite
from lunar_api.schemas.studio.contracts import validate
from lunar_api.storage.database import DATABASE_ERRORS

_STORAGE_ERRORS = (*DATABASE_ERRORS, OSError, ValueError)


class LocalChatStore:
    def __init__(self, store):
        self.store = store

    async def call(self, operation, *args, **kwargs):
        try:
            return await run_blocking(operation, *args, **kwargs)
        except HtmlDocumentNotFound:
            raise ServiceError(404, "chat-storage-unavailable", "文档不存在。") from None
        except _STORAGE_ERRORS:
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

    @staticmethod
    def write_body(value):
        try:
            return ChatMessageWrite.model_validate(
                {key: value[key] for key in ("role", "content", "status", "metadata_json")}
            ).model_dump()
        except (KeyError, ValidationError):
            raise ServiceError(400, "invalid-chat-request", "聊天记录格式无效。") from None

    async def save(self, document, message, value):
        saved = await self.call(
            self.store.save_chat_message, document, message, **self.write_body(value)
        )
        return self.message(saved, document)

    async def finish_with_run(self, document, messages, runs, request_id, result):
        def persist(connection):
            for identity, value in messages:
                saved = self.store.save_chat_message(
                    document, identity, connection=connection, **self.write_body(value)
                )
                self.message(saved, document)

        await self.call(runs.finish, request_id, result=result, persist_chat=persist)
