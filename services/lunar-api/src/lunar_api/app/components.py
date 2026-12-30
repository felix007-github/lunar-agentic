"""Assemble and manage platform and tenant resources."""

from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass
from types import SimpleNamespace

import httpx
from lunar_ai.client import AIClient

from lunar_api.common.blocking import run_blocking
from lunar_api.common.concurrency import ConversationLocks
from lunar_api.config import Settings
from lunar_api.integrations.search.provider import Provider as SearchProvider
from lunar_api.repositories.citations.repository import CitationRepository
from lunar_api.repositories.search.repository import Repository as SearchRepository
from lunar_api.runtime.documents import resources as document_resources
from lunar_api.runtime.search import resources as search_resources
from lunar_api.runtime.studio import resources as studio_resources
from lunar_api.services.citations.reader import CitationDocumentReader
from lunar_api.services.conversations import ConversationService
from lunar_api.services.library.preindex import LibraryPreindex
from lunar_api.services.library.service import LibraryService
from lunar_api.services.library.shared import SharedLibraryCatalog
from lunar_api.storage.database import PostgresDatabase
from lunar_api.storage.documents.edit_events import EditLeaseEvents


def _resolve_database(settings: Settings, database: PostgresDatabase | None):
    if database is not None:
        return database, False
    if not settings.database_url:
        raise ValueError("DATABASE_URL is required to start the PostgreSQL application.")
    return PostgresDatabase(settings.database_url, settings.database_schema_prefix), True


class PlatformComponents:
    """Resources owned by the public application."""

    def __init__(self, settings: Settings, *, overrides: dict | None):
        from lunar_api.runtime.tenancy import TenantApplications
        from lunar_api.services.auth.service import AuthService

        overrides = dict(overrides or {})
        self.settings = settings
        self.database, self._owns_database = _resolve_database(settings, overrides.get("database"))
        try:
            self.auth = AuthService(
                self.database,
                session_hours=settings.auth_session_hours,
                cookie_secure=settings.auth_cookie_secure,
                registration_enabled=settings.auth_registration_enabled,
            )
            self.shared_library = SharedLibraryCatalog(settings, self.database)
            self.shared_library.preindex = LibraryPreindex(
                self.shared_library,
                overrides.get("library_preindex_client")
                or AIClient(
                    base_url=settings.search_config.get("LUNAR_AI_URL"),
                    token=settings.search_config.get("LUNAR_AI_TOKEN"),
                    timeout=15,
                ),
            )
            self._edit_lease_events = EditLeaseEvents(self.database.dsn)
            self.tenants = TenantApplications(
                settings,
                self.database,
                overrides=overrides,
                shared_library=self.shared_library,
                edit_lease_events=self._edit_lease_events,
            )
        except BaseException:
            if self._owns_database:
                self.database.close()
            raise

    @asynccontextmanager
    async def lifespan(self):
        async with AsyncExitStack() as stack:
            if self._owns_database:
                stack.push_async_callback(run_blocking, self.database.close)
            stack.push_async_callback(run_blocking, self.shared_library.close)
            if self.settings.auth_local_admin:
                await run_blocking(self.auth.ensure_local_admin)
            await run_blocking(self.shared_library.migrate_existing_documents)
            await stack.enter_async_context(self._edit_lease_events.lifespan())
            await stack.enter_async_context(self.shared_library.risk_reminders.lifespan())
            await stack.enter_async_context(self.tenants.lifespan())
            await stack.enter_async_context(self.shared_library.preindex.lifespan())
            await stack.enter_async_context(self.shared_library.risk_scanner.lifespan())
            yield


@dataclass(frozen=True)
class UserServices:
    documents: SimpleNamespace
    studio: SimpleNamespace
    library: LibraryService


class UserComponents:
    """Resources scoped to one user's workspace."""

    def __init__(
        self,
        settings: Settings,
        *,
        database: PostgresDatabase | None,
        overrides: dict | None,
        model_capacity,
    ):
        overrides = dict(overrides or {})
        self.settings = settings
        self._overrides = overrides
        self.database, self._owns_database = _resolve_database(
            settings, database or overrides.get("database")
        )
        try:
            self.database.bind_file_root(settings.paths["documents"])
            search_provider = overrides.get("search_provider") or SearchProvider(
                settings.search_config
            )
            self.citations = CitationRepository(self.database)
            search_repository = overrides.get("search_repository") or SearchRepository(
                self.database
            )
            conversation_locks = ConversationLocks()
            self.conversations = ConversationService(
                search_repository, self.citations, locks=conversation_locks
            )
            self.search = search_resources.create_resources(
                provider=search_provider,
                repository=search_repository,
                conversations=self.conversations,
                locks=conversation_locks,
                document_reader=CitationDocumentReader(self.citations),
                model_concurrency=settings.search_model_concurrency,
                model_capacity=model_capacity,
                database=self.database,
            )
        except BaseException:
            if self._owns_database:
                self.database.close()
            raise

    @asynccontextmanager
    async def lifespan(self):
        settings, overrides = self.settings, self._overrides
        async with AsyncExitStack() as stack:
            if self._owns_database:
                stack.push_async_callback(run_blocking, self.database.close)
            documents = await stack.enter_async_context(
                document_resources.resources(
                    settings.paths["documents"],
                    store=overrides.get("documents_store"),
                    database=self.database,
                )
            )
            client = await stack.enter_async_context(httpx.AsyncClient(follow_redirects=False))
            studio = await stack.enter_async_context(
                studio_resources.resources(
                    settings.studio,
                    documents,
                    provider=overrides.get("studio_provider"),
                    retrieval=overrides.get("studio_retrieval"),
                    chat_service=overrides.get("studio_chat_service"),
                    run_store=overrides.get("studio_run_store"),
                    database=self.database,
                    ai_client=AIClient(
                        base_url=settings.studio_config.get("LUNAR_AI_URL"),
                        token=settings.studio_config.get("LUNAR_AI_TOKEN"),
                        timeout=600,
                        client=client,
                    ),
                )
            )
            library = await run_blocking(LibraryService, documents.store)
            await stack.enter_async_context(search_resources.lifespan(self.search))
            yield UserServices(documents, studio, library)
