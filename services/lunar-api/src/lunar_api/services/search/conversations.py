"""Search-only metadata commands used by the isolated module test factory."""

from lunar_api.common.blocking import run_blocking
from lunar_api.common.concurrency import ConversationLocks

from lunar_api.repositories.search.repository import Repository


class LocalConversations:
    def __init__(self, repository: Repository, locks: ConversationLocks):
        self.repository = repository
        self.locks = locks

    async def rename(self, identifier: str, title: str) -> dict:
        async with self.locks.hold(identifier):
            return await run_blocking(self.repository.rename_conversation, identifier, title)

    async def delete(self, identifier: str) -> None:
        async with self.locks.hold(identifier):
            await run_blocking(self.repository.delete_conversation, identifier)
