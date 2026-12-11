"""Assistant use cases and model status, independent of HTTP routes."""

import asyncio

from lunar_api.common.blocking import run_blocking
from lunar_api.common.errors import ServiceError
from lunar_api.integrations.search.provider import model_identity
from lunar_api.services.search.chat import ChatAgent

AI_STATUS_TIMEOUT_SECONDS = 2.0


class SearchService:
    def __init__(self, repository, provider, locks, conversations, document_reader, model_capacity):
        self.repository = repository
        self.provider = provider
        self.locks = locks
        self.conversations = conversations
        self.document_reader = document_reader
        self.model_capacity = model_capacity

    def chat_worker(
        self,
        *,
        contract_lookup=None,
        contract_company="",
        material_lookup=None,
        material_reader=None,
        library_snapshot=None,
        library_validate=None,
        company_aliases=None,
    ):
        return ChatAgent(
            self.repository,
            self.provider,
            document_reader=self.document_reader,
            contract_lookup=contract_lookup,
            contract_company=contract_company,
            material_lookup=material_lookup,
            material_reader=material_reader,
            library_snapshot=library_snapshot,
            library_validate=library_validate,
            company_aliases=company_aliases,
        )

    async def state(self):
        # Conversation history is available even if the AI worker is offline.
        provider = self.provider
        return {
            "configured": provider.public().get("configured", False),
            "model": model_identity(provider),
            "running": self.locks.locked(),
            "conversations": await run_blocking(self.repository.conversations),
        }

    async def ai_status(self):
        provider = self.provider
        binder = getattr(provider, "bind_ai", None)
        try:
            if binder is not None:
                async with asyncio.timeout(AI_STATUS_TIMEOUT_SECONDS):
                    provider = await binder()
        except (ServiceError, TimeoutError):
            return {"status": "unavailable", "model": model_identity(provider)}
        status = "ready" if provider.public().get("configured") else "unconfigured"
        return {"status": status, "model": model_identity(provider)}
