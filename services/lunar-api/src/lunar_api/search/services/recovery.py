"""Read-only recovery views; resuming a task always requires an explicit command."""

from lunar_api.common.blocking import run_blocking

import copy

from lunar_api.common.errors import ServiceError
from lunar_api.search.services.graph import GRAPH_VERSION


class ChatRecovery:
    def __init__(self, agent, repository, identity, suite_version, runtime_version, *, tools_error=None):
        self.agent = agent
        self.repository = repository
        self.identity = identity
        self.suite_version = suite_version
        self.runtime_version = runtime_version
        self.tools_error = tools_error

    async def status(self, request_id):
        run = await run_blocking(self.repository.run, request_id)
        snapshot = run["snapshot"]
        resumable = run["status"] == "interrupted"
        reason = run.get("reason")
        expected = {
            "model": self.identity(), "runtimeVersion": self.runtime_version,
            "suiteVersion": self.suite_version, "graphVersion": GRAPH_VERSION,
        }
        if resumable and self.tools_error:
            resumable, reason = False, self.tools_error
        if resumable and any(snapshot.get(key) != value for key, value in expected.items()):
            resumable, reason = False, "模型或执行版本已变化，请重新提问。"
        chat = await run_blocking(self.repository.conversation, run["conversationId"])
        if resumable and (not chat["messages"] or chat["messages"][-1].get("requestId") != request_id):
            resumable, reason = False, "会话已有后续消息，请重新提问。"
        if resumable and self.agent.checkpoint_path is None:
            resumable, reason = False, "当前执行器未启用持久化进度。"

        stage = run["stage"]
        completed, pending = [], []
        if run["status"] == "running" or (run["status"] == "interrupted" and resumable):
            saved = await self.agent.snapshot(request_id)
            if saved is not None:
                steps = saved.values.get("trace", [])
                completed = [step["kind"] for step in steps]
                pending = list(saved.next)
                if steps:
                    stage = {"id": steps[-1]["kind"], "text": steps[-1]["name"]}
                if not saved.next and not all(key in saved.values for key in ("summary", "evaluation", "messages", "raw")):
                    if not await self.agent.can_resume_initial(request_id, snapshot["task"], snapshot["skill"],snapshot.get('manifest')):
                        resumable, reason = False, "执行进度不完整，无法继续，请重新提问。"
            else:
                stage = {"id": "prepared", "text": "问题理解与搜索快照"}
            if "understand_question" not in completed:
                completed.insert(0, "understand_question")
        result = {
            "requestId": request_id, "conversationId": run["conversationId"],
            "status": run["status"], "stage": stage, "updatedAt": run["updatedAt"],
            "resumable": resumable, "completedSteps": completed, "nextSteps": pending,
        }
        if reason:
            result["reason"] = reason
        return result

    async def conversation(self, chat):
        result = copy.deepcopy(chat)
        for message in result["messages"]:
            if message.get("role") != "assistant" or not message.get("requestId"):
                continue
            try:
                message["run"] = await self.status(message["requestId"])
            except ServiceError as error:
                if error.status != 404:
                    raise
        return result
