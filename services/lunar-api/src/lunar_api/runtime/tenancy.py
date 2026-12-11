"""Own isolated business applications without sharing request-dependent app state."""

from __future__ import annotations

import asyncio
import copy
import re
from contextlib import AsyncExitStack, asynccontextmanager

from lunar_api.common.blocking import run_blocking
from lunar_api.config import Settings
from lunar_api.storage.database import PostgresDatabase

_USER_ID = re.compile(r"[0-9a-f]{32}\Z")
_PRIVATE_PREFIX = re.compile(r"user_[0-9a-f]{24}\Z")
_PROVIDER_OVERRIDES = frozenset({"search_provider", "studio_provider"})


def user_settings(settings: Settings, database: PostgresDatabase, user: dict) -> Settings:
    """The authenticated database identity selects storage; request inputs never do."""
    identifier = user.get("id", "")
    prefix = user.get("storagePrefix", "")
    if not isinstance(identifier, str) or not _USER_ID.fullmatch(identifier):
        raise ValueError("Invalid user storage identity.")
    original = prefix == database.schema_prefix
    if not original and (not isinstance(prefix, str) or not _PRIVATE_PREFIX.fullmatch(prefix)):
        raise ValueError("Invalid user storage namespace.")
    scoped = copy.copy(settings)
    scoped.database_url = database.dsn
    scoped.database_schema_prefix = prefix
    scoped.paths = dict(settings.paths)
    scoped.studio_config = dict(settings.studio_config)
    scoped.search_config = dict(settings.search_config)
    if not original:
        scoped.data_dir = settings.data_dir / "users" / identifier
        scoped.paths = {role: scoped.data_dir / role for role in settings.paths}
        collection = str(
            settings.studio_config.get("QDRANT_COLLECTION", "lunar_orchestrator_chunks")
        )
        scoped.studio_config["QDRANT_COLLECTION"] = collection[:200] + "__user_" + identifier
    return scoped


class TenantApplications:
    """Lazily initialize each user's pool, stores and tasks once per API lifecycle."""

    def __init__(
        self,
        settings: Settings,
        database: PostgresDatabase,
        *,
        overrides=None,
        shared_library=None,
        edit_lease_events=None,
    ):
        self.settings = settings
        self.database = database
        self.shared_library = shared_library
        self.edit_lease_events = edit_lease_events
        self.overrides = {
            key: value for key, value in (overrides or {}).items() if key in _PROVIDER_OVERRIDES
        }
        self._applications = {}
        self._lock = None
        self._stack = None
        self._model_capacity = None

    @asynccontextmanager
    async def lifespan(self):
        self._lock = asyncio.Lock()
        self._model_capacity = asyncio.Semaphore(self.settings.search_model_concurrency)
        async with AsyncExitStack() as stack:
            self._stack = stack
            try:
                yield self
            finally:
                self._stack = None
                self._applications.clear()

    async def application_for(self, user):
        if self._stack is None:
            raise RuntimeError("The authenticated application is not running.")
        scoped = user_settings(self.settings, self.database, user)
        identifier = user["id"]
        existing = self._applications.get(identifier)
        if existing is not None:
            if existing.state.database.schema_prefix != scoped.database_schema_prefix:
                raise ValueError("User storage identity changed during this application lifecycle.")
            return existing
        async with self._lock:
            if self._stack is None:
                raise RuntimeError("The authenticated application is stopping.")
            owner_stack = self._stack
            existing = self._applications.get(identifier)
            if existing is not None:
                if existing.state.database.schema_prefix != scoped.database_schema_prefix:
                    raise ValueError(
                        "User storage identity changed during this application lifecycle."
                    )
                return existing
            stack = AsyncExitStack()
            try:
                database = self.database
                if scoped.database_schema_prefix != self.database.schema_prefix:
                    database = PostgresDatabase(
                        self.database.dsn, scoped.database_schema_prefix, max_size=4
                    )
                    stack.push_async_callback(run_blocking, database.close)
                # Import here to keep the public factory and manager dependency acyclic.
                from lunar_api.app import create_user_app

                application = await run_blocking(
                    create_user_app,
                    scoped,
                    database=database,
                    overrides=self.overrides,
                    model_capacity=self._model_capacity,
                )
                application.state.shared_library = self.shared_library
                application.state.edit_lease_events = self.edit_lease_events
                await stack.enter_async_context(application.router.lifespan_context(application))
                # Initialization can outlive shutdown (or a later manager lifespan).
                # Keep ownership until the same running lifespan accepts cleanup.
                if self._stack is not owner_stack:
                    raise RuntimeError("The authenticated application is stopping.")
                owner_stack.push_async_callback(stack.aclose)
            except BaseException:
                await stack.aclose()
                raise
            self._applications[identifier] = application
            return application

    async def dispatch(self, scope, user, receive, send):
        application = await self.application_for(user)
        # Each request gets its own scope and its tenant's app object. Background
        # work keeps that immutable app reference when another user is dispatched.
        tenant_scope = dict(scope)
        tenant_scope["app"] = application
        tenant_scope["state"] = {**scope.get("state", {}), "user": user}
        await application(tenant_scope, receive, send)
