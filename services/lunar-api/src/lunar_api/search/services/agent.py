"""Search application entry point shared by chat and fixed tasks."""

import copy
from uuid import uuid4

from lunar_api.common.errors import ServiceError
from lunar_api.search.infrastructure.tools_client import ToolsClient
from lunar_api.search.services.graph import SearchContext, build_workflow, execution_info
from lunar_api.search.services.tools import LegalTools, summary_markdown, validate_skill
from lunar_api.search.storage.checkpoints import (
    PostgresCheckpointTarget, checkpoint_backend, checkpoints_available, open_checkpoints,
)


class SearchAgent:
    def __init__(self, checkpoint_path: PostgresCheckpointTarget | None = None, tools_client=None):
        checkpoint_backend(checkpoint_path)
        self.tools_client = tools_client or ToolsClient()
        self.workflow = build_workflow()
        self.checkpoint_path = checkpoint_path

    @property
    def execution(self):
        return execution_info()

    async def snapshot(self, run_id):
        if not checkpoints_available(self.checkpoint_path):
            return None
        async with open_checkpoints(self.checkpoint_path) as saver:
            config = self.config(run_id)
            if await saver.aget_tuple(config) is None:
                return None
            return await build_workflow(saver).aget_state(config)

    @staticmethod
    def config(run_id):
        return {"configurable": {"thread_id": run_id}, "recursion_limit": 16}

    @staticmethod
    def initial_state(task, skill, manifest=None):
        result = {
            "task": copy.deepcopy(task), "skill": copy.deepcopy(skill), "index": 0,
            "selected": [], "sources": [], "trace": [],
        }
        if manifest is not None:
            result['manifest'] = copy.deepcopy(manifest)
        return result

    async def can_resume_initial(self, run_id, task, skill, manifest=None):
        if not checkpoints_available(self.checkpoint_path):
            return False
        async with open_checkpoints(self.checkpoint_path) as saver:
            existing = await saver.aget_tuple(self.config(run_id))
            return existing is not None and existing.checkpoint["channel_values"].get("__start__") == self.initial_state(task, skill, manifest)

    async def execute(self, task, skill, call, on_tools=None, on_step=None, *, run_id=None, resume=False, catalog_fingerprint=None):
        # Freeze the selected skill and request before the first awaited operation.
        validate_skill({key: skill.get(key) for key in ("name", "reason", "steps")})
        task, skill = copy.deepcopy(task), copy.deepcopy(skill)
        async with self.tools_client.session(catalog_fingerprint) as session:
            result = await self._execute(task, skill, call, on_tools, on_step, run_id, resume, session)
            await session.verify()
            return result

    async def _execute(self, task, skill, call, on_tools, on_step, run_id, resume, session):
        initial = self.initial_state(task, skill, session.manifest)
        context = SearchContext(LegalTools(session), call, on_tools, on_step)
        if run_id is not None and self.checkpoint_path is not None:
            async with open_checkpoints(self.checkpoint_path) as saver:
                workflow = build_workflow(saver)
                config = self.config(run_id)
                existing = await saver.aget_tuple(config)
                if existing is not None and not resume:
                    raise ServiceError(409, "此请求已有执行进度，请读取结果或显式继续执行。")
                if existing is not None:
                    saved = await workflow.aget_state(config)
                    if saved.values and saved.values.get('manifest') != initial['manifest']:
                        raise ServiceError(409, "保存的资料工具身份与当前版本不一致，请重新提问。")
                    if any(key in saved.values and saved.values[key] != initial[key] for key in ("task", "skill", "manifest")):
                        raise ServiceError(409, "保存的执行进度与原请求快照不一致。")
                    saved_input = existing.checkpoint["channel_values"].get("__start__")
                    if saved_input is not None and saved_input != initial:
                        raise ServiceError(409, "保存的初始执行进度与原请求快照不一致。")
                    # The input checkpoint may have pending START writes while
                    # get_state().next is still empty. It is not a finished run.
                    if not saved.next and saved_input is None:
                        if not all(key in saved.values for key in ("summary", "evaluation", "messages", "raw")):
                            raise ServiceError(409, "执行进度缺少完整结果，不能恢复。")
                        state = saved.values
                    else:
                        state = await workflow.ainvoke(None, config, context=context, durability="sync")
                else:
                    state = await workflow.ainvoke(initial, config, context=context, durability="sync")
        else:
            if resume:
                raise ServiceError(409, "当前执行器没有启用持久化进度，不能恢复。")
            state = await self.workflow.ainvoke(initial, context=context, config={"recursion_limit": 16})
        return {
            "id": run_id or str(uuid4()),
            "task": state["task"],
            "skillId": state["skill"]["id"],
            "sources": state["sources"],
            "trace": state["trace"],
            "messages": state["messages"],
            "raw": state["raw"],
            "summary": state["summary"],
            "text": summary_markdown(state["summary"]),
            "calls": int(bool(state["sources"])),
            "evaluation": state["evaluation"],
            "execution": self.execution,
            "catalogFingerprint": session.fingerprint,
        }
