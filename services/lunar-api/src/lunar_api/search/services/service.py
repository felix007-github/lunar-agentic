"""Search use cases, execution bindings and recovery; independent of HTTP routes."""

import asyncio
import hashlib
from uuid import uuid4

from lunar_api.common.blocking import run_blocking
from lunar_api.common.concurrency import LimitedProvider
from lunar_api.common.errors import ServiceError

from ..runtime import SUITE_VERSION, identity, implementation_version
from .chat import ChatAgent
from .tools import BASE_SKILL, LABELS, TASKS, skill_markdown, task_for
from ..storage.repository import now


class SearchService:
    def __init__(
        self,
        repository,
        provider,
        agent,
        tools_client,
        locks,
        conversations,
        document_reader,
        model_capacity,
    ):
        self.repository = repository
        self.provider = provider
        self.agent = agent
        self.tools_client = tools_client
        self.locks = locks
        self.conversations = conversations
        self.document_reader = document_reader
        self.model_capacity = model_capacity
        self.local_runtime = implementation_version(
            document_reader, checkpoint_target=agent.checkpoint_path,
        )

    def limit_provider(self, provider):
        return LimitedProvider(provider, self.model_capacity)

    async def binding(self):
        manifest = await self.tools_client.manifest()
        runtime = hashlib.sha256(
            (self.local_runtime + "\nlegal-tools/v2:" + manifest["fingerprint"]).encode()
        ).hexdigest()[:20]
        return {"manifest": manifest, "runtime": runtime}

    async def optional_binding(self):
        try:
            return await self.binding(), None
        except ServiceError as error:
            return None, error

    async def active(self, bound=None):
        head = await run_blocking(self.repository.head)
        runtime = bound["runtime"] if bound else None
        incompatible = head.get("model") and (
            head["model"] != identity(self.provider) or head.get("runtimeVersion") != runtime
        )
        if incompatible:
            return {
                **BASE_SKILL,
                "revision": head["revision"],
                "fallbackReason": "模型或工具实现改变，已验证 skill 暂不适用。",
            }
        return head

    def chat_worker(self, bound=None, error=None):
        return ChatAgent(
            self.agent,
            self.repository,
            self.provider,
            lambda: identity(self.provider),
            SUITE_VERSION,
            bound["runtime"] if bound else None,
            manifest=bound["manifest"] if bound else None,
            local_runtime_version=self.local_runtime,
            tools_error=error.message if error else None,
            document_reader=self.document_reader,
        )

    async def history_worker(self, chat=None, run=None):
        needs_identity = (run is not None and run["status"] == "interrupted") or (
            chat is not None and any(m.get("status") == "interrupted" for m in chat["messages"])
        )
        if needs_identity:
            bound, error = await self.optional_binding()
            return self.chat_worker(bound, error)
        return self.chat_worker()

    async def state(self):
        bound, error = await self.optional_binding()
        skill = await self.active(bound)
        head, searches, chats = await run_blocking(
            lambda: (
                self.repository.head(),
                self.repository.searches(),
                self.repository.conversations(),
            )
        )
        return {
            "currentSkill": {**skill, "markdown": skill_markdown(skill)},
            "publishedSkill": head,
            "tasks": [task_for(t["id"]) for t in TASKS],
            "tools": LABELS,
            "model": identity(self.provider),
            "configured": self.provider.public().get("configured", False),
            "searches": searches,
            "suiteVersion": SUITE_VERSION,
            "service": "legal-search",
            "running": self.locks.locked(),
            "runtimeVersion": bound["runtime"] if bound else None,
            "conversations": chats,
            "localRuntimeVersion": self.local_runtime,
            "catalogFingerprint": bound["manifest"]["fingerprint"] if bound else None,
            "toolService": {
                "online": bound is not None,
                "url": self.tools_client.url,
                **({"error": error.message} if error else {}),
            },
            "execution": self.agent.execution,
        }

    async def execute(self, task_id):
        if not self.provider.public().get("configured"):
            raise ServiceError(503, "法律搜索服务尚未配置模型。")
        bound = await self.binding()
        skill = await self.active(bound)
        async with self.locks.hold("public:" + str(uuid4())):
            before = identity(self.provider)

            async def call(messages):
                return await asyncio.wait_for(self.provider.complete(messages), 90)

            result = await self.agent.execute(
                task_for(task_id),
                skill,
                call,
                catalog_fingerprint=bound["manifest"]["fingerprint"],
            )
            result["model"] = identity(self.provider)
            if result["model"] != before:
                raise ServiceError(409, "模型配置在执行中变化。")
            result.update(
                suiteVersion=SUITE_VERSION,
                runtimeVersion=bound["runtime"],
                localRuntimeVersion=self.local_runtime,
                createdAt=now(),
            )
            await run_blocking(self.repository.save_execution, result, "public")
            return result

    async def snapshot(self, identifier):
        return await run_blocking(self.repository.execution, identifier)
