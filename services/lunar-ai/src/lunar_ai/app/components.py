"""Dependencies and execution capabilities for the internal AI application."""

import asyncio
import copy
import importlib
from contextlib import aclosing, asynccontextmanager

import httpx

from lunar_ai.errors import AIServiceError
from lunar_ai.identity import describe, implementation_fingerprint
from lunar_ai.integrations.models.runtime import Model
from lunar_ai.runtime.operation import rpc_operation


class Context:
    def __init__(self, settings, *, overrides=None):
        self.settings = settings
        self.overrides = dict(overrides or {})
        self.client = None
        self.data_bank_vector_client = None
        self.models = {}
        self.data_bank_pageindex = None
        self.role_configs = {
            role: copy.deepcopy(settings.role_config(role)) for role in ("search", "studio")
        }
        self.capacity = asyncio.Semaphore(settings.concurrency)
        self.library_retrieval_capacity = asyncio.Semaphore(min(2, settings.concurrency))
        self.library_preindex_capacity = asyncio.Semaphore(1)
        self.model_capacities = {
            "search": asyncio.Semaphore(settings.search_model_concurrency),
            "studio": asyncio.Semaphore(settings.concurrency),
        }

    def capacity_for(self, operation):
        if operation == "search.library_retrieve":
            return self.library_retrieval_capacity
        if operation == "search.library_preindex":
            return self.library_preindex_capacity
        return self.capacity

    def model(self, role):
        if role not in ("search", "studio"):
            raise AIServiceError(422, "invalid-model-role", "Unknown model role.")
        if role not in self.models:
            supplied = self.overrides.get("models", {}).get(role)
            model = (
                supplied
                if supplied is not None
                else Model(self.role_configs[role], role, self.client)
            )
            self.models[role] = LimitedModel(model, self.model_capacities[role])
        return self.models[role]

    @asynccontextmanager
    async def lifespan(self, _app):
        injected = self.overrides.get("http_client")
        # A forwarded Qdrant connection can close before its next HTTP request.
        async with (
            httpx.AsyncClient(follow_redirects=False) as client,
            httpx.AsyncClient(
                follow_redirects=False, limits=httpx.Limits(max_keepalive_connections=0)
            ) as vector_client,
        ):
            self.client = injected or client
            self.data_bank_vector_client = injected or vector_client
            self.models.clear()
            try:
                yield
            finally:
                try:
                    if self.data_bank_pageindex is not None:
                        await self.data_bank_pageindex.aclose()
                finally:
                    self.data_bank_pageindex = None
                    engine = getattr(self, "data_bank_retrieval", None)
                    self.data_bank_retrieval = None
                    close = getattr(engine, "aclose", None)
                    if close is not None:
                        await close()


class LimitedModel:
    """Limit actual model calls, including fan-out inside a single Agent operation."""

    def __init__(self, model, capacity):
        self.model_adapter, self.capacity = model, capacity

    def __getattr__(self, name):
        return getattr(self.model_adapter, name)

    async def complete(self, messages, on_delta=None):
        async with self.capacity:
            if on_delta is None:
                return await self.model_adapter.complete(messages)
            return await self.model_adapter.complete(messages, on_delta=on_delta)

    async def stream(self, messages):
        async with self.capacity:
            async with aclosing(self.model_adapter.stream(messages)) as stream:
                async for chunk in stream:
                    yield chunk


def _identity_role(payload, context):
    role = payload.get("role")
    if set(payload) != {"role"} or not isinstance(role, str) or role not in context.identities:
        raise AIServiceError(422, "invalid-model-role", "Unknown model role.")
    return role


@rpc_operation(_identity_role)
async def _identity(role, context):
    return copy.deepcopy(context.identities[role])


def assemble_operations(context, *, overrides=None):
    settings = context.settings
    operations = {}
    for name in (
        "integrations.models.runtime",
        "runtime.search.operations",
        "runtime.studio.operations",
    ):
        try:
            module = importlib.import_module("lunar_ai." + name)
        except ModuleNotFoundError as error:
            # Optional capability modules may be absent from deliberately slim builds.
            if error.name == "lunar_ai." + name or (
                error.name and ("lunar_ai." + name).startswith(error.name + ".")
            ):
                continue
            raise
        module.register(operations)
    operations.update((overrides or {}).get("operations", {}))
    implementation = implementation_fingerprint()
    context.identities = {
        role: describe(
            role,
            context.role_configs[role],
            implementation,
            settings.token,
            model=context.overrides.get("models", {}).get(role),
            retrieval_config=context.role_configs["studio"] if role == "search" else None,
        )
        for role in ("search", "studio")
    }

    operations["system.identity"] = _identity
    return operations
