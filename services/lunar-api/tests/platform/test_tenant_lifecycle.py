"""Tenant initialization owns all resources until its running lifespan accepts them."""

import asyncio
import threading
from contextlib import AsyncExitStack, asynccontextmanager
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI

from lunar_api import app as app_module
from lunar_api.config import Settings
from lunar_api.runtime import tenancy
from lunar_api.runtime.documents import resources as documents_module


@pytest.fixture
def environment(tmp_path, monkeypatch):
    pools = []

    class Database:
        def __init__(self, dsn, schema_prefix, **kwargs):
            self.dsn = dsn
            self.schema_prefix = schema_prefix
            self.closed = False
            pools.append(self)

        def close(self):
            self.closed = True

    monkeypatch.setattr(tenancy, "PostgresDatabase", Database)
    database = Database("postgresql://unit.invalid/test", "original")
    user = {"id": uuid4().hex, "storagePrefix": "user_" + uuid4().hex[:24]}
    settings = Settings(data_dir=tmp_path, env_file=None, environ={})
    return tenancy.TenantApplications(settings, database), user, pools


@pytest.mark.anyio
async def test_shutdown_during_initialization_closes_unadopted_application(
    environment, monkeypatch
):
    manager, user, pools = environment
    entering, finish = asyncio.Event(), asyncio.Event()
    stopped = []

    @asynccontextmanager
    async def lifespan(app):
        try:
            entering.set()
            await finish.wait()
            yield
        finally:
            stopped.append(app)

    def factory(_settings, *, database, **kwargs):
        application = FastAPI(lifespan=lifespan)
        application.state.database = database
        return application

    monkeypatch.setattr(app_module, "create_user_app", factory)
    running = manager.lifespan()
    await running.__aenter__()
    initializing = asyncio.create_task(manager.application_for(user))
    try:
        await asyncio.wait_for(entering.wait(), 5)
        await running.__aexit__(None, None, None)
    finally:
        finish.set()
    with pytest.raises(RuntimeError, match="stopping"):
        await initializing
    assert len(stopped) == 1
    assert pools[1].closed
    assert not pools[0].closed
    assert manager._applications == {}


@pytest.mark.anyio
async def test_cancelled_factory_waits_for_worker_and_closes_private_pool(environment, monkeypatch):
    manager, user, pools = environment
    entering, finish = asyncio.Event(), threading.Event()
    loop = asyncio.get_running_loop()

    def factory(_settings, *, database, **kwargs):
        loop.call_soon_threadsafe(entering.set)
        assert finish.wait(5)
        return SimpleNamespace(state=SimpleNamespace(database=database))

    monkeypatch.setattr(app_module, "create_user_app", factory)
    async with manager.lifespan():
        initializing = asyncio.create_task(manager.application_for(user))
        try:
            await asyncio.wait_for(entering.wait(), 5)
            initializing.cancel()
        finally:
            finish.set()
        with pytest.raises(asyncio.CancelledError):
            await initializing
        assert pools[1].closed
        assert not pools[0].closed
        assert manager._applications == {}


@pytest.mark.anyio
async def test_failed_initialization_closes_private_pool_and_allows_retry(environment, monkeypatch):
    manager, user, pools = environment
    attempts = []
    stopped = []

    @asynccontextmanager
    async def lifespan(app):
        try:
            if len(attempts) == 1:
                raise ValueError("Initialization failed")
            yield
        finally:
            stopped.append(app)

    def factory(_settings, *, database, **kwargs):
        application = FastAPI(lifespan=lifespan)
        application.state.database = database
        attempts.append(application)
        return application

    monkeypatch.setattr(app_module, "create_user_app", factory)
    async with manager.lifespan():
        with pytest.raises(ValueError, match="Initialization failed"):
            await manager.application_for(user)
        assert pools[1].closed
        assert manager._applications == {}
        application = await manager.application_for(user)
        assert application is attempts[1]
        assert not pools[2].closed
    assert pools[2].closed
    assert stopped == attempts
    assert not pools[0].closed


@pytest.mark.anyio
async def test_cancelled_document_startup_finishes_before_owner_closes_pool(tmp_path, monkeypatch):
    database = SimpleNamespace(closed=False)
    entering, finish = asyncio.Event(), threading.Event()
    observations = []
    loop = asyncio.get_running_loop()

    def store(_path, *, database):
        loop.call_soon_threadsafe(entering.set)
        assert finish.wait(5)
        observations.append(database.closed)
        return SimpleNamespace(database=database)

    monkeypatch.setattr(documents_module, "Store", store)

    async def initialize():
        async with AsyncExitStack() as stack:
            stack.callback(setattr, database, "closed", True)
            await stack.enter_async_context(documents_module.resources(tmp_path, database=database))

    initializing = asyncio.create_task(initialize())
    try:
        await asyncio.wait_for(entering.wait(), 5)
        initializing.cancel()
        # Cancellation cannot release the pool while its storage constructor is
        # still running in a worker. The worker remains blocked until finally.
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(asyncio.shield(initializing), 0.05)
        assert not database.closed
    finally:
        finish.set()
        with pytest.raises(asyncio.CancelledError):
            await initializing
    assert observations == [False]
    assert database.closed
