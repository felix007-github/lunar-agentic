import asyncio
import copy
import json
from contextlib import asynccontextmanager, closing, suppress
from lunar_api.loop.core.paths import SERVICE_ROOT
from uuid import uuid4

from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import StreamingResponse

from lunar_api.loop.memory.governance import admission, initialize, policy, record, status, timestamp, utcnow
from lunar_api.loop.ai.agent import Agent
from lunar_api.loop.memory.context import build_messages, runtime_policy
from lunar_api.loop.memory.recall import recall
from lunar_api.loop.memory.evidence import capture
from lunar_api.loop.memory.learning import consolidate
from lunar_api.loop.storage.store import Store, conversation, now
from lunar_api.loop.core.protocol import ServiceError, error_response, event, read_body, required_text
from lunar_api.loop.evaluation.importer import prepare_import
from lunar_api.loop.memory.rollback import apply_rollback, before_replacement, capture_rollback, plan_rollback
from lunar_api.loop.memory.matters import bind_scope, validate_matter, visible
from lunar_api.loop.api.evolution import evolution_router
from lunar_api.loop.evolution.repository import EvolutionRepository
from lunar_api.loop.evolution.service import EvolutionService
from lunar_api.loop.evolution.summary import TASK as SUMMARY_TASK
from lunar_api.loop.evolution.workflow_eval import workflow_messages
from lunar_api.loop.api.review import review_router
from lunar_api.loop.review.repository import ReviewRepository
from lunar_api.loop.api.legal import legal_router
from lunar_api.loop.legal.repository import LegalRepository
from lunar_api.loop.legal.service import LegalService
from lunar_api.loop.execution.repository import RunRepository
from lunar_api.loop.api.runs import runs_router
from lunar_api.loop.api.evaluations import evaluations_router
from lunar_api.loop.evaluation.experiments.repository import ExperimentRepository
from lunar_api.loop.evaluation.experiments.service import ExperimentService
from lunar_api.loop.evaluation.experiments.report import summarize as summarize_experiment


class LoopResources:
    """Loop-owned persistence, independent workers and local module ports."""

    async def record_legal(self, result):
        return {'reviewId': self.legal.record(result)}

    async def ingest_snapshot(self, snapshot):
        if snapshot.get('application') != 'studio':
            raise ServiceError(403, 'Studio 只能提交自己的运行快照。')
        return self.executions.ingest(snapshot)


def create_resources(data_dir, *,store=None,ai=None,search_runtime=None,evaluation_executor=None,legal_client=None,evaluation_client=None):
    from lunar_api.loop.legal.client import LegalClient
    from lunar_api.loop.evaluation.experiments.client import OrchestratorClient
    store = store or Store(data_dir)
    resources = LoopResources()
    legal_client = legal_client or LegalClient(search_runtime)
    evaluation_client = evaluation_client or OrchestratorClient(evaluation_executor)
    ai = ai or Agent()
    state = store.state
    worker = None
    evolution = EvolutionService(EvolutionRepository(store.path), ai)
    reviews = ReviewRepository(store.path)
    executions = RunRepository(store.path)
    legal = LegalService(LegalRepository(store.path), ai, reviews, legal_client, executions)
    experiments = ExperimentService(ExperimentRepository(store.path), evaluation_client)

    def pending():
        return [(c, m) for c in state["conversations"] for m in c["messages"]
                if m.get("status") == "complete" and m.get("autoMemory", {}).get("status") in ("pending", "processing")]

    async def learn_automatically():
        while True:
            async with store.lock:
                jobs = pending()
                if not jobs:
                    return
                chat, assistant = jobs[0]
                index = chat["messages"].index(assistant)
                user = chat["messages"][index - 1]
                chat_id, answer_id = chat["id"], assistant["id"]
                matter_id = chat.get("matterId")
                version = state["version"]
                snapshot = [{"role": m["role"], "content": m["content"]}
                            for m in chat["messages"][max(0, index - 11):index]
                            if m.get("status") == "complete"]
                assistant["autoMemory"] = {"status": "processing"}
                store.save()
            try:
                observer = ai.observe_matter if matter_id and hasattr(ai, "observe_matter") else ai.observe
                observation = await asyncio.wait_for(observer(snapshot), 20)
                if not isinstance(observation, dict):
                    raise ValueError("Invalid observation")
                async with store.lock:
                    live_chat = next((c for c in state["conversations"] if c["id"] == chat_id), None)
                    live_answer = next((m for m in live_chat["messages"] if m["id"] == answer_id), None) if live_chat else None
                    if live_answer is None:
                        continue
                    if version != state["version"]:
                        live_answer["autoMemory"] = {"status": "skipped", "reason": "记忆在分析期间发生变更，跳过旧结果。"}
                    else:
                        before = copy.deepcopy(state)
                        try:
                            live_answer["autoMemory"] = consolidate(state, live_chat, user, live_answer, observation)
                            store.save()
                        except Exception:
                            state.clear()
                            state.update(before)
                            raise
                    store.save()
            except asyncio.CancelledError:
                raise
            except Exception:
                async with store.lock:
                    for c in state["conversations"]:
                        for m in c["messages"]:
                            if m["id"] == answer_id:
                                m["autoMemory"] = {"status": "failed", "reason": "自动记忆分析失败或超时；回答已保留。"}
                    store.save()

    def schedule_learning():
        nonlocal worker
        if hasattr(ai, "observe") and (worker is None or worker.done()):
            worker = asyncio.create_task(learn_automatically())
            resources.memory_worker = worker

    @asynccontextmanager
    async def lifespan():
        evolution.repository.interrupt_pending()
        legal.repository.interrupt_pending()
        experiments.repository.interrupt_pending(summarize_experiment)
        schedule_learning()
        try:
            yield
        finally:
            await evolution.close()
            await legal.close()
            await experiments.close()
            if worker is not None:
                worker.cancel()
                with suppress(asyncio.CancelledError):
                    await worker

    app = APIRouter()
    resources.store = store
    resources.ai = ai
    resources.evolution = evolution
    resources.reviews = reviews
    resources.legal = legal
    resources.executions = executions
    resources.experiments = experiments
    resources.memory_worker = None
    resources.router = app
    resources.lifespan = lifespan
    app.include_router(evolution_router(evolution))
    app.include_router(review_router(reviews, store))
    app.include_router(legal_router(legal))
    app.include_router(runs_router(executions))
    app.include_router(evaluations_router(experiments))

    def acquire():
        if store.lock.locked():
            raise ServiceError(409, "当前有任务正在执行，请稍后重试。")

    def chat_for(value):
        chat = next((c for c in state["conversations"] if c["id"] == value.get("conversationId")), None)
        if chat is None:
            raise ServiceError(404, "会话不存在。")
        return chat

    @app.get("/api/rsi/state")
    async def get_state():
        return {**store.view(), "busy": store.lock.locked(), "ai": ai.public()}

    @app.post("/api/rsi/conversations")
    async def new_conversation(request: Request):
        value = await read_body(request)
        matter_id = validate_matter(value.get("matterId"))
        acquire()
        async with store.lock:
            if len(state["conversations"]) >= 100:
                raise ServiceError(400, "Demo 最多保存 100 个会话。")
            chat = conversation(matter_id)
            state["conversations"].insert(0, chat)
            store.save()
            return {**store.view(), "conversation": chat}

    @app.post("/api/rsi/evaluations/import")
    async def import_evaluation(request: Request):
        value = await read_body(request)
        relative = required_text(value.get("report"), "评测报告路径", 250)
        root = (SERVICE_ROOT / ".cache" / "evaluations").resolve()
        path = (root / relative).resolve()
        if not path.is_relative_to(root) or path.suffix != ".json":
            raise ServiceError(400, "只能导入评测目录内的 JSON 报告。")
        if not path.is_file():
            raise ServiceError(404, "评测报告不存在。")
        if path.stat().st_size > 5_000_000:
            raise ServiceError(400, "评测报告过大。")
        try:
            report = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(report, dict):
                raise ValueError
        except (ValueError, UnicodeError):
            raise ServiceError(400, "评测报告格式无效。")
        acquire()
        async with store.lock:
            try:
                plan = prepare_import(state, report, relative)
            except (KeyError, IndexError, TypeError):
                raise ServiceError(400, "评测报告缺少完整场景或回答数据。")
            before = {key: list(state[key]) for key in ("conversations", "memories", "proposals")}
            version = state["version"]
            try:
                state["conversations"][:0] = plan["conversations"]
                state["memories"].extend(plan["memories"])
                state["proposals"][:0] = plan["proposals"]
                if plan["conversations"]:
                    state["version"] += 1
                store.save()
            except Exception:
                for key, items in before.items():
                    state[key][:] = items
                state["version"] = version
                raise
            return {**store.view(), "imported": {key: len(items) for key, items in plan.items()}}

    @app.delete("/api/rsi/conversations/{conversation_id}")
    async def delete_conversation(conversation_id: str):
        acquire()
        async with store.lock:
            chat = chat_for({"conversationId": conversation_id})
            state["conversations"].remove(chat)
            state["proposals"] = [p for p in state["proposals"]
                                  if p["conversationId"] != conversation_id]
            memories = []
            memory_changed = False
            for memory in state["memories"]:
                if memory.get("conversationId") == conversation_id:
                    memory_changed = True
                    if memory["scope"] == "conversation":
                        continue
                    # Global lessons outlive the chat; detach deleted provenance.
                    memory["conversationId"] = None
                    memory["sourceProposalId"] = None
                    if memory.get("evidence"):
                        memory["evidence"]["sourceDeleted"] = True
                memories.append(memory)
            state["memories"] = memories
            if memory_changed:
                state["version"] += 1
            if not state["conversations"]:
                state["conversations"].append(conversation())
            store.save()
            return store.view()

    @app.post("/api/rsi/memories/{memory_id}")
    @app.delete("/api/rsi/memories/{memory_id}")
    async def update_memory(memory_id: str, request: Request):
        value = await read_body(request)
        acquire()
        async with store.lock:
            memory = next((m for m in state["memories"] if m["id"] == memory_id), None)
            if memory is None:
                raise ServiceError(404, "记忆不存在。")
            if request.method == "DELETE":
                state["memories"].remove(memory)
            elif type(value.get("active")) is bool:
                if value["active"]:
                    if memory.get("replacedBy") or memory.get("rolledBackAt"):
                        raise ServiceError(409, "这条记忆已被替代，请通过新反馈重新生成候选。")
                    approved = policy(memory, value)
                    duplicate, conflicts = admission([m for m in state["memories"] if m["id"] != memory_id], memory, approved, memory.get("conversationId"))
                    if duplicate or conflicts:
                        raise ServiceError(409, "存在重复或冲突记忆，请通过候选替换流程启用。")
                    initialize(memory, approved)
                memory["active"] = value["active"]
                if not value["active"]:
                    memory["disabledAtVersion"] = state["version"] + 1
                record(memory, "enabled" if value["active"] else "disabled")
            else:
                raise ServiceError(400, "记忆状态无效。")
            state["version"] += 1
            store.save()
            return store.view()

    @app.delete("/api/rsi/proposals/{proposal_id}")
    async def delete_proposal(proposal_id: str):
        acquire()
        async with store.lock:
            proposal = next((p for p in state["proposals"] if p["id"] == proposal_id), None)
            if proposal is None:
                raise ServiceError(404, "改进记录不存在。")
            state["proposals"].remove(proposal)
            # Keep enabled memories and their evidence snapshots intact.
            store.save()
            return store.view()

    @app.post("/api/rsi/proposals/{proposal_id}/rollback")
    async def rollback_update(proposal_id: str, request: Request):
        value = await read_body(request)
        acquire()
        async with store.lock:
            if type(value.get("expectedVersion")) is not int or value["expectedVersion"] != state["version"]:
                raise ServiceError(409, "记忆版本已变化，请刷新后重新查看撤销结果。")
            proposal = next((p for p in state["proposals"] if p["id"] == proposal_id), None)
            if proposal is None:
                raise ServiceError(404, "改进记录不存在。")
            plan = plan_rollback(state, proposal)
            if value.get("restoreIds") != sorted(m["id"] for m in plan["restored"]):
                raise ServiceError(409, "可恢复的上一版本已变化，请刷新后重新确认。")
            touched = [plan["target"], *plan["restored"]]
            snapshots = [(m, copy.deepcopy(m)) for m in touched]
            old_proposal, version = copy.deepcopy(proposal), state["version"]
            try:
                apply_rollback(state, proposal, plan)
                store.save()
            except Exception:
                for memory, before in snapshots:
                    memory.clear()
                    memory.update(before)
                proposal.clear()
                proposal.update(old_proposal)
                state["version"] = version
                raise
            return {**store.view(), "rollback": proposal["rollback"]}

    def candidate(value):
        proposal = next((p for p in state["proposals"] if p["id"] == value.get("proposalId")), None)
        if proposal is None:
            raise ServiceError(404, "候选记忆不存在。")
        if not proposal["judgment"]["passed"]:
            raise ServiceError(400, "此候选未通过评估，不能启用。")
        if proposal["activated"]:
            raise ServiceError(409, "这条记忆已经启用过。")
        approved = policy(proposal["lesson"], value)
        duplicate, conflicts = admission(state["memories"], proposal["lesson"], approved, proposal["conversationId"])
        return proposal, approved, duplicate, conflicts

    @app.post("/api/rsi/reset")
    async def reset_all_data():
        acquire()
        if ((evolution.task is not None and not evolution.task.done()) or evolution.playground.lock.locked() or legal.lock.locked() or legal.task and not legal.task.done() or experiments.running):
            raise ServiceError(409, "工作流验证或交互演示正在执行，请先停止或等待结束后清空。")
        async with store.lock:
            before = copy.deepcopy(state)
            try:
                state["memories"].clear()
                state["proposals"].clear()
                state["conversations"][:] = [conversation()]
                state["version"] += 1
                with closing(store.connect()) as db, db:
                    db.execute("BEGIN IMMEDIATE")
                    store.write(db)
                    evolution.repository.reset(db)
                    reviews.reset(db)
                    legal.repository.reset(db)
                    executions.reset(db)
                    experiments.repository.reset(db)
            except Exception:
                state.clear()
                state.update(before)
                raise
            evolution.run_id = None
            evolution.task = None
            return store.view()

    @app.post("/api/rsi/governance/reset")
    async def reset_memory():
        acquire()
        async with store.lock:
            state["memories"].clear()
            state["proposals"].clear()
            state["version"] += 1
            for _, message in pending():
                message["autoMemory"] = {"status": "skipped", "reason": "记忆已清空，取消旧学习任务。"}
            store.save()
            return store.view()

    @app.post("/api/rsi/governance/preview")
    async def preview(request: Request):
        value = await read_body(request)
        acquire()
        async with store.lock:
            _, approved, duplicate, conflicts = candidate(value)
            return {"policy": approved, "duplicate": ({"id": duplicate["id"], "title": duplicate["title"]} if duplicate else None),
                    "conflicts": [{"id": m["id"], "title": m["title"], "lesson": m["lesson"]} for m in conflicts]}

    @app.post("/api/rsi/activate")
    async def activate(request: Request):
        value = await read_body(request)
        acquire()
        async with store.lock:
            proposal, approved, duplicate, conflicts = candidate(value)
            actual = sorted(m["id"] for m in conflicts)
            if actual and value.get("confirmConflictIds") != actual:
                raise ServiceError(409, "冲突记忆需要重新预览并确认替换。")
            if not duplicate and len(state["memories"]) >= 100:
                raise ServiceError(400, "记忆已达上限，请先删除旧记忆。")
            if duplicate:
                memory = duplicate
                initialize(memory, {**approved, "key": duplicate["key"]})
                record(memory, "duplicate_confirmed", proposalId=proposal["id"])
            else:
                memory = {**proposal["lesson"], "id": str(uuid4()),
                          "conversationId": proposal["conversationId"], "createdAt": now(),
                          "active": True, "sourceProposalId": proposal["id"]}
                initialize(memory, approved)
                state["memories"].append(memory)
            if proposal.get("evidence"):
                memory.setdefault("evidence", proposal["evidence"].copy())
            before = before_replacement(conflicts)
            for old in conflicts:
                old.update(active=False, replacedBy=memory["id"])
                record(old, "superseded", replacementId=memory["id"])
            proposal.update(activated=True, memoryId=memory["id"], approvedPolicy=approved)
            if not duplicate:
                capture_rollback(proposal, memory, before, conflicts)
            state["version"] += 1
            store.save()
            return store.view()

    @app.post("/api/rsi/chat")
    async def chat(request: Request):
        value = await read_body(request)
        content = required_text(value.get("message"), "消息")
        acquire()
        selected_chat = chat_for(value)
        if value.get("task") not in (None, SUMMARY_TASK):
            raise ServiceError(400, "不支持的任务类型。")
        summary_task = value.get("task") == SUMMARY_TASK or (bool(selected_chat.get("matterId")) and content.rstrip("。？！!? ") in (
            "总结本案背景", "请总结本案背景", "帮我总结本案背景", "请总结本案的交付日期和争议事项"))
        if summary_task and (not selected_chat.get("matterId") or value.get("useMemory") is False):
            raise ServiceError(400, "请先选择案件并开启 Memory，再总结当前案件。")
        if summary_task and not hasattr(ai, "answer_once"):
            raise ServiceError(503, "当前 AI 服务不支持案件总结任务。")
        if "matterId" in value and value["matterId"] != selected_chat.get("matterId"):
            raise ServiceError(400, "此会话已绑定案件；切换案件请新建对话，不能混用历史。")
        if len(selected_chat["messages"]) >= 100:
            raise ServiceError(400, "当前会话已达 100 条消息，请新建会话。")

        async def output():
            assistant = None
            async with store.lock:
                try:
                    history = selected_chat["messages"]
                    sources, omitted = [], 0
                    prepared = None
                    if summary_task:
                        prepared = evolution.prepare_task(state["memories"], selected_chat["matterId"], content)
                        sources, omitted = prepared["sources"], prepared["omitted"]
                        ids = {s["id"] for s in sources}
                        memories = [{**m, "reason": "当前案件的生效陈述"} for m in state["memories"] if m["id"] in ids]
                        decisions = [{"id": m["id"], "title": m["title"], "used": m["id"] in ids,
                                      "reason": "当前案件的生效陈述" if m["id"] in ids else "本次总结未选用"}
                                     for m in state["memories"] if visible(m, selected_chat["id"], selected_chat.get("matterId"))]
                        recall_info = {"mode": "matter_workflow", "candidateCount": len(sources), "omitted": omitted, "toolCalls": prepared["toolCalls"]}
                    elif value.get("useMemory") is False:
                        memories, decisions = [], [{"id": m["id"], "title": m["title"], "used": False, "reason": "本轮已关闭 Memory"}
                                                   for m in state["memories"] if visible(m, selected_chat["id"], selected_chat.get("matterId"))]
                        recall_info = {"mode": "off", "candidateCount": 0}
                    else:
                        memories, decisions, recall_info = await recall(state["memories"], content, selected_chat["id"], ai, value.get("ignorePreferences") is True, selected_chat.get("matterId"))
                    user = {"id": str(uuid4()), "role": "user", "content": content, "status": "complete", "createdAt": now()}
                    current_policy = runtime_policy(state["memories"], memories, selected_chat["id"], state["version"],
                                                    value.get("useMemory") is not False, value.get("ignorePreferences") is True, selected_chat.get("matterId"))
                    messages = workflow_messages(prepared, prepared["strategy"]["instruction"], content) if summary_task else build_messages(history + [user], memories, current_policy)
                    for selected in memories:
                        source = next(m for m in state["memories"] if m["id"] == selected["id"])
                        source["useCount"] = source.get("useCount", 0) + 1
                        source["lastUsedAt"] = timestamp(utcnow())
                    assistant = {"id": str(uuid4()), "role": "assistant", "content": "", "status": "streaming",
                                 "memoryIds": [m["id"] for m in memories],
                                 "trace": {"memoryPolicy": current_policy, "recall": recall_info, "memoryDecisions": decisions, "memories": [{key: m[key] for key in
                                            ("id", "title", "lesson", "type", "scope", "reason", "matterId", "assertionStatus") if key in m}
                                            for m in memories], "messages": messages, "version": state["version"]}}
                    history.extend([user, assistant])
                    if selected_chat["title"] == "新的对话":
                        selected_chat["title"] = content[:24]
                    store.save()
                    yield event("start", {"user": user, "assistant": assistant})
                    if summary_task:
                        text, task_trace = await evolution.summarize(sources, content, selected_chat["id"], prepared)
                        if omitted:
                            text += f"\n\n本轮按工作流选用 {len(sources)} 条生效案件陈述，另有 {omitted} 条未纳入。"
                        assistant["trace"].update(summaryTask=task_trace, messages=task_trace["messages"])
                        assistant.update(content=text, model=ai.public().get("model"), status="complete")
                        yield event("delta", {"text": text})
                    else:
                        async for kind, item in ai.generate(messages):
                            if kind == "delta":
                                assistant["content"] += item["text"]
                                yield event("delta", item)
                            elif kind == "done":
                                assistant.update(content=item["text"], model=item["model"], status="complete")
                    if not summary_task and assistant["status"] == "complete" and hasattr(ai, "observe"):
                        assistant["autoMemory"] = {"status": "pending"}
                    store.save()
                    if assistant.get("autoMemory"):
                        schedule_learning()
                    yield event("done", {"assistant": assistant, "memoryUpdates": [{"id": m["id"], "useCount": m.get("useCount", 0), "lastUsedAt": m.get("lastUsedAt"), "governanceStatus": status(m)} for m in state["memories"]]})
                except asyncio.CancelledError:
                    if assistant and assistant["status"] != "complete":
                        assistant.update(status="cancelled", error="请求已取消。")
                        store.save()
                    raise
                except Exception as error:
                    message = error.message if isinstance(error, ServiceError) else "后端请求失败，请重试。"
                    if assistant:
                        assistant.update(status="failed", error=message)
                        store.save()
                    yield event("error", {"error": message})
        return streaming(output())

    @app.post("/api/rsi/learn")
    async def learn(request: Request):
        value = await read_body(request)
        feedback = required_text(value.get("feedback"), "反馈", 4000)
        acquire()
        selected_chat = chat_for(value)
        history = selected_chat["messages"]
        index = next((i for i, m in enumerate(history) if m["id"] == value.get("messageId")
                      and m["role"] == "assistant" and m["status"] == "complete"), -1)
        if index < 1:
            raise ServiceError(400, "只能从完整回答中学习。")
        original, task = history[index], history[index - 1]["content"]

        async def output():
            async with store.lock:
                try:
                    yield event("stage", {"text": "正在调用模型，根据你的反馈提炼经验…"})
                    lesson = await ai.reflect(task, original["content"], feedback)
                    if lesson.get("skip"):
                        yield event("done", {"skipped": True, "reason": lesson["reason"]})
                        return
                    if lesson.get("type") == "fact":
                        raise ServiceError(400, "案件陈述请直接在选定案件的聊天中提供，不从回答反馈推断事实。")
                    bind_scope(lesson, selected_chat)
                    evidence = capture(lesson, feedback, selected_chat["id"], original["id"])
                    yield event("lesson", lesson)
                    yield event("stage", {"text": "使用候选经验重新回答原始任务…"})
                    prior = [{key: m[key] for key in ("id", "type", "scope", "lesson")}
                             for m in original["trace"]["memories"]]
                    messages = build_messages(history[:index], prior + [{"id": "candidate", **lesson}])
                    revised = None
                    async for kind, item in ai.generate(messages):
                        if kind == "delta":
                            yield event("rewrite", item)
                        elif kind == "done":
                            revised = item
                    yield event("stage", {"text": "独立模型调用正在盲序比较原回答与新回答…"})
                    judgment = await ai.judge(task, feedback, original["content"], revised["text"])
                    proposal = {"id": str(uuid4()), "conversationId": selected_chat["id"],
                                "messageId": original["id"], "feedback": feedback, "lesson": lesson, "evidence": evidence,
                                "before": original["content"], "after": revised["text"], "judgment": judgment,
                                "activated": False, "createdAt": now(),
                                "trace": {"model": revised["model"], "replayMessages": messages}}
                    state["proposals"].insert(0, proposal)
                    del state["proposals"][100:]
                    store.save()
                    yield event("done", {"proposal": proposal})
                except Exception as error:
                    message = error.message if isinstance(error, ServiceError) else "学习流程失败，请重试。"
                    yield event("error", {"error": message})
        return streaming(output())

    return resources


def create_app(store=None, ai=None, legal_client=None, evaluation_client=None):
    """Isolated module test factory; the production app composes resources."""
    resources=create_resources(SERVICE_ROOT/'.data'/'loop',store=store,ai=ai,legal_client=legal_client,evaluation_client=evaluation_client)
    @asynccontextmanager
    async def lifespan(app):
        async with resources.lifespan():yield
    app=FastAPI(lifespan=lifespan)
    app.state.loop=resources
    app.add_exception_handler(ServiceError,error_response)
    app.include_router(resources.router)
    from lunar_api.http import configure_http
    configure_http(app,port=4319)
    return app


def streaming(generator):
    return StreamingResponse(generator, media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
