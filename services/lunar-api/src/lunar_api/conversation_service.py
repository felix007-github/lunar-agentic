"""Coordinate search history and citation attachments with one transaction owner."""

from contextlib import contextmanager

from lunar_api.citations.repository import now
from lunar_api.common.blocking import run_blocking
from lunar_api.common.concurrency import ConversationLocks
from lunar_api.storage.sqlite import atomic_databases


class ConversationService:
    def __init__(self, repository, citation_repository, *, locks=None):
        self.repository = repository
        self.citations = citation_repository
        self.locks = locks or ConversationLocks()

    @contextmanager
    def transaction(self):
        with atomic_databases(self.repository.connect, {"citations": self.citations.path}) as db:
            self.citations.ensure_schema(db, schema="citations")
            yield db

    async def delete(self, identifier):
        async with self.locks.hold(identifier):
            await run_blocking(self._delete, identifier)

    async def rename(self, identifier, title):
        async with self.locks.hold(identifier):
            return await run_blocking(self.repository.rename_conversation, identifier, title)

    async def get(self, identifier):
        return await run_blocking(self.repository.conversation, identifier)

    def _delete(self, identifier):
        with self.transaction() as db:
            self.repository.delete_conversation(identifier, connection=db)
            self.citations.detach_conversation(identifier, connection=db, schema="citations")

    async def upload(self, filename, source, characters, existing, conversation_id, instruction):
        if not conversation_id:
            return await run_blocking(
                self.citations.create, filename, source, characters, existing, None, instruction
            )
        async with self.locks.hold(conversation_id):
            return await run_blocking(
                self._upload, filename, source, characters, existing, conversation_id, instruction
            )

    def _upload(self, filename, source, characters, existing, conversation_id, instruction):
        with self.transaction() as db:
            self.repository.conversation(conversation_id, connection=db)
            value = self.citations.create(
                filename,
                source,
                characters,
                existing,
                conversation_id,
                instruction,
                connection=db,
                schema="citations",
            )
            self.repository.attach_citation(
                conversation_id, value["id"], filename, instruction, connection=db
            )
            return value

    async def for_document(self, identifier):
        value = await run_blocking(self.citations.get, identifier)
        async with self.locks.hold(value.get("conversationId") or "citation:" + identifier):
            return await run_blocking(self._for_document, identifier)

    def _for_document(self, identifier):
        with self.transaction() as db:
            value = self.citations.load(db, identifier, schema="citations")
            chat = self.repository.attach_citation(
                value.get("conversationId"),
                identifier,
                value["filename"],
                value.get("instruction", ""),
                connection=db,
            )
            if value.get("conversationId") != chat["id"]:
                value.update(
                    conversationId=chat["id"], revision=value["revision"] + 1, updatedAt=now()
                )
                self.citations.save(db, value, schema="citations")
            self.repository.sync_citation(
                chat["id"], identifier, value["analysisMessage"], value["revision"], connection=db
            )
            return self.repository.conversation(chat["id"], connection=db)

    async def sync_document(self, identifier):
        return await run_blocking(self._sync_document, identifier)

    def _sync_document(self, identifier):
        with self.transaction() as db:
            value = self.citations.load(db, identifier, schema="citations")
            if value.get("conversationId"):
                self.repository.sync_citation(
                    value["conversationId"],
                    identifier,
                    value["analysisMessage"],
                    value["revision"],
                    connection=db,
                )
            return value
