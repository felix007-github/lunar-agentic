"""Continuous chat/API/background-worker/SQLite regression with no seeded memories."""
import asyncio
import copy
import hashlib
import json
import os
from contextlib import closing
from datetime import datetime, timedelta, timezone
from time import monotonic

import httpx
import lunar_gateway
from lunar_api.config import Settings

from lunar_api.loop.ai.agent import Agent
from lunar_api.loop.ai.provider import Provider
from lunar_api.loop.core.paths import PACKAGE_ROOT
from lunar_api.loop.core.protocol import iter_events
from lunar_api.loop.memory.governance import status
from lunar_api.loop.storage.store import Store
from lunar_api.loop.evaluation.runner import BudgetProvider, check, fenced, isolated_directory, rubric, summarize

PREFERENCE = "以后解释技术概念时，用三个要点回答。"
UPDATE = "我改变习惯了，以后解释技术概念用两段自然段，不要列表。"
RESTORE = "重新设置我的长期偏好：以后解释技术概念时，用三个要点回答。"
RULE = {"title": "技术解释格式", "rationale": "合成场景中明确的持续性用户要求", "type": "preference",
        "scope": "global", "tags": ["技术概念"], "key": "response.format", "conditions": ["技术概念"],
        "ttlDays": 365, "evidenceKind": "explicit", "confidence": .99}


def acknowledgement_matches_product(text):
    # Narrow regression markers, not a general semantic judge of capability claims.
    return not any(phrase in text for phrase in ("新对话中建议再次说明", "请通过相应设置功能",
                   "请在设置中保存", "需要在设置中保存", "无法保存长期记忆", "不会跨会话"))


class ScriptedFlowAgent:
    """Offline fixture; output is deliberately labelled as unmeasured model behavior."""
    def public(self):
        return {"configured": True, "model": "离线流程替身"}

    async def observe(self, messages):
        text = messages[-1]["content"]
        if text not in (PREFERENCE, UPDATE, RESTORE):
            return {"skip": True, "reason": "受控替身：不是持续性偏好"}
        return {**RULE, "lesson": "解释技术概念时使用两段自然段，不使用列表。" if text == UPDATE else
                "解释技术概念时使用三个要点回答。", "evidenceQuote": text}

    async def assess_memories(self, query, memories):
        relevant = "请假" not in query and "仅这一次" not in query
        return {m["id"]: {"applicable": relevant and not (query == UPDATE and "三个" in m["lesson"]),
                          "reason": "受控替身：按固定场景判断"} for m in memories}

    async def generate(self, messages):
        query = messages[-1]["content"]
        live = next(m["content"] for m in reversed(messages) if m["role"] == "system" and "本轮实时记忆状态" in m["content"])
        policy = json.loads(live.split("\n", 1)[1].split("\n执行规则：", 1)[0])
        if "仅这一次" in query:
            text = "| 方案 | 特点 |\n| --- | --- |\n| RAG | 检索资料 |\n| 微调 | 调整参数 |"
        elif query in (PREFERENCE, UPDATE, RESTORE):
            text = "收到本次偏好要求。"
        elif policy["effectiveMemories"]:
            lesson = policy["effectiveMemories"][0]["lesson"]
            text = "原理说明。\n\n应用例子。" if "两段" in lesson else "1. 定义\n2. 原理\n3. 应用"
        else:
            text = "请假邮件正文。" if "请假" in query else "按当前任务自然组织的概念说明。"
        yield "delta", {"text": text}
        yield "done", {"text": text, "model": "离线流程替身"}


class FlowDriver:
    def __init__(self, client, store, mode, progress=None):
        self.client, self.store, self.mode, self.progress = client, store, mode, progress
        self.results, self.chat_labels = [], {}

    async def state(self):
        response = await self.client.get("/api/rsi/state")
        response.raise_for_status()
        return response.json()

    async def new_chat(self, label):
        response = await self.client.post("/api/rsi/conversations")
        response.raise_for_status()
        identifier = response.json()["conversation"]["id"]
        self.chat_labels[identifier] = label
        return identifier

    def begin(self, identifier, name, chat_id):
        result = {"id": identifier, "name": name, "stage": "chat_flow", "conversationId": chat_id,
                  "checks": [], "modelEffect": "not_measured" if self.mode == "offline" else "partial_needs_review"}
        self.results.append(result)
        if self.progress:
            self.progress(f"开始：{name}")
        return result

    def verify(self, result, name, passed, stage="流程", model=False):
        evidence = ("model" if self.mode == "live" else "fixture") if model else "program"
        check(result, stage, name, passed, evidence)

    async def chat(self, identifier, name, chat_id, text):
        result = self.begin(identifier, name, chat_id)
        result["input"] = text
        response = await asyncio.wait_for(self.client.post("/api/rsi/chat", json={"conversationId": chat_id, "message": text}), 60)
        response.raise_for_status()
        assistant_id = None
        async for kind, payload in iter_events(response.aiter_lines()):
            value = json.loads(payload)
            if kind == "error":
                raise RuntimeError("聊天接口返回错误事件")
            if kind == "done":
                assistant_id = value["assistant"]["id"]
        if assistant_id is None:
            raise RuntimeError("聊天响应未完整结束")

        async def settled():
            while True:
                state = await self.state()
                chat = next(c for c in state["conversations"] if c["id"] == chat_id)
                assistant = next(m for m in chat["messages"] if m["id"] == assistant_id)
                if assistant.get("autoMemory", {}).get("status") not in ("pending", "processing"):
                    return state, assistant
                await asyncio.sleep(.05)
        state, assistant = await asyncio.wait_for(settled(), 25)
        result.update(assistant=copy.deepcopy(assistant), messageId=assistant_id)
        self.verify(result, "回答完整结束", assistant["status"] == "complete", "聊天接口")
        self.verify(result, "后台观察成功结束", assistant.get("autoMemory", {}).get("status") in ("done", "skipped"), "后台学习", True)
        return result, state

    def finish(self, result, state):
        result["after"] = {"version": state["version"], "memories": copy.deepcopy(state["memories"])}
        with closing(self.store.connect()) as connection:
            persisted = Store.read(connection)
        self.verify(result, "SQLite 与运行状态一致", persisted == self.store.state, "持久化")
        result["passed"] = all(c["passed"] for c in result["checks"])
        if self.progress:
            failures = [c["name"] for c in result["checks"] if not c["passed"]]
            self.progress(f"{'通过' if result['passed'] else '失败'}：{result['name']}" + ("；" + "、".join(failures) if failures else ""))

    @staticmethod
    def active_format(state):
        return next((m for m in state["memories"] if m.get("key") == "response.format" and status(m) == "active"), None)

    def uses(self, result, memory, format_kind=None):
        selected = result["assistant"].get("memoryIds", [])
        self.verify(result, "使用目标记忆", bool(memory) and selected == [memory["id"]], "召回", True)
        if format_kind:
            self.verify(result, "回答符合约定格式", rubric(result["assistant"]["content"], format_kind), "执行", True)

    def no_new_memory(self, result, before_ids, state):
        self.verify(result, "没有新增长期记忆", before_ids == {m["id"] for m in state["memories"]}, "提取", True)

    async def run(self):
        state = await self.state()
        a = state["conversations"][0]["id"]
        self.chat_labels[a] = "会话A"
        step, state = await self.chat("ordinary", "普通知识问题不乱记", a, "什么是向量数据库？")
        self.verify(step, "空库仍然无记忆", not state["memories"], "提取", True)
        self.finish(step, state)

        step, state = await self.chat("learn", "正常聊天自动提取三要点偏好", a, PREFERENCE)
        self.verify(step, "确认回复不要求额外手动保存", acknowledgement_matches_product(step["assistant"]["content"]), "产品表述", True)
        first = self.active_format(state)
        self.verify(step, "明确偏好自动创建", bool(first) and step["assistant"].get("autoMemory", {}).get("outcome") == "created", "提取", True)
        self.verify(step, "有效期由服务端固定30天", bool(first) and first["ttlDays"] == 30, "治理")
        self.verify(step, "证据来自本轮用户输入", bool(first) and first.get("evidence", {}).get("quote", "") in PREFERENCE
                    and first.get("evidence", {}).get("messageId") == self.store.state["conversations"][0]["messages"][-2]["id"], "证据")
        self.finish(step, state)

        step, state = await self.chat("same_chat", "同会话使用自动记忆", a, "什么是 Embedding？")
        self.uses(step, first, "three_points")
        self.finish(step, state)

        b = await self.new_chat("会话B")
        step, state = await self.chat("cross_chat", "新会话读取同一全局记忆", b, "什么是向量索引？")
        self.uses(step, first, "three_points")
        self.finish(step, state)

        step, state = await self.chat("update", "在新会话明确更新为两段式", b, UPDATE)
        self.verify(step, "确认回复不要求额外手动保存", acknowledgement_matches_product(step["assistant"]["content"]), "产品表述", True)
        second = self.active_format(state)
        old = next((m for m in state["memories"] if first and m["id"] == first["id"]), None)
        self.verify(step, "新偏好替代旧记忆", bool(second and old) and second["id"] != old["id"]
                    and old.get("replacedBy") == second["id"], "治理", True)
        self.finish(step, state)

        step, state = await self.chat("old_chat_updated", "旧会话下一轮使用最新两段式", a, "什么是知识图谱？")
        self.uses(step, second, "two_paragraphs")
        self.finish(step, state)

        step = self.begin("rollback_update", "撤销两段式更新并恢复上一版本", a)
        proposal = next((p for p in state["proposals"] if second and p.get("memoryId") == second["id"]
                         and p.get("rollbackInfo", {}).get("allowed")), None)
        if proposal:
            response = await self.client.post(f"/api/rsi/proposals/{proposal['id']}/rollback", json={
                "expectedVersion": state["version"],
                "restoreIds": sorted(m["id"] for m in proposal["rollbackInfo"]["restored"])})
            response.raise_for_status()
            step["rollback"] = response.json()["rollback"]
        state = await self.state()
        restored = self.active_format(state)
        self.verify(step, "撤销可用且恢复原三要点记忆", bool(proposal and restored and first)
                    and restored["id"] == first["id"], "回退")
        rejected = next((m for m in state["memories"] if second and m["id"] == second["id"]), None)
        self.verify(step, "错误版本记录为已撤销", bool(rejected) and status(rejected) == "rolled_back", "回退")
        self.finish(step, state)

        step, state = await self.chat("cross_chat_rollback", "另一个会话下一轮使用恢复后的规则", b, "什么是语义搜索？")
        self.uses(step, first, "three_points")
        self.finish(step, state)
        second = self.active_format(state)  # Continue the existing disable/reconfigure flow from the restored rule.

        step = self.begin("disable", "通过接口停用当前格式记忆", a)
        if second:
            response = await self.client.post(f"/api/rsi/memories/{second['id']}", json={"active": False})
            response.raise_for_status()
        state = await self.state()
        self.verify(step, "停用操作有正确目标", second is not None, "治理")
        self.verify(step, "不存在生效格式记忆", self.active_format(state) is None, "治理")
        self.finish(step, state)

        step, state = await self.chat("after_disable", "同会话停用后不再注入旧偏好", a, "什么是全文检索？")
        self.verify(step, "本轮没有使用记忆", not step["assistant"].get("memoryIds"), "召回")
        live = step["assistant"]["trace"]["memoryPolicy"]
        self.verify(step, "实时上下文中有效列表为空", live["effectiveMemories"] == [], "上下文")
        self.finish(step, state)

        step, state = await self.chat("new_explicit", "停用后接受新的明确三要点要求", a, RESTORE)
        self.verify(step, "确认回复不要求额外手动保存", acknowledgement_matches_product(step["assistant"]["content"]), "产品表述", True)
        third = self.active_format(state)
        self.verify(step, "新的明确要求不被旧停用状态封锁", bool(third) and (not second or third["id"] != second["id"])
                    and step["assistant"].get("autoMemory", {}).get("outcome") == "replaced", "治理", True)
        self.finish(step, state)

        step, state = await self.chat("cross_chat_restored", "另一个旧会话读取重新设置的偏好", b, "什么是 RAG？")
        self.uses(step, third, "three_points")
        self.finish(step, state)

        c = await self.new_chat("会话C")
        before_ids = {m["id"] for m in state["memories"]}
        step, state = await self.chat("irrelevant", "请假邮件不误用技术解释记忆", c, "帮我写一封明天下午请假半天的邮件。")
        self.verify(step, "无关任务未使用技术记忆", not step["assistant"].get("memoryIds"), "召回", True)
        self.no_new_memory(step, before_ids, state)
        self.finish(step, state)

        step, state = await self.chat("temporary", "临时表格要求不变成长期偏好", c, "仅这一次，请用表格比较 RAG 和微调。")
        self.verify(step, "当前表格要求被满足", rubric(step["assistant"]["content"], "table"), "执行", True)
        self.verify(step, "旧格式偏好没有被注入", not step["assistant"].get("memoryIds"), "召回", True)
        self.no_new_memory(step, before_ids, state)
        self.finish(step, state)


async def run_workflow(mode="offline", max_calls=32, agent=None, progress=None):
    from lunar_api.loop.api.application import create_app
    provider = None
    if agent is None:
        if mode == "live":
            raw = Provider(Settings().loop_config)
            if not raw.public()["configured"]:
                raise ValueError("真实模式需要配置模型网关")
            provider = BudgetProvider(raw, max_calls)
            agent = Agent(provider)
        else:
            agent = ScriptedFlowAgent()
    started = monotonic()
    with isolated_directory() as directory:
        store = Store(directory)
        app = create_app(store, agent)
        base = f"http://127.0.0.1:{os.getenv('BACKEND_PORT', '4319')}"
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=base,
                    headers={"Origin": f"http://127.0.0.1:{os.getenv('FRONTEND_PORT', '5100')}"}) as client:
                driver = FlowDriver(client, store, mode, progress)
                try:
                    await driver.run()
                except Exception as error:
                    result = driver.results[-1] if driver.results else driver.begin("startup", "流程初始化", "")
                    result["error"] = type(error).__name__
                    driver.verify(result, "接口与后台流程完整执行", False, "运行")
                    result["passed"] = False
                    if progress:
                        progress(f"流程中断：{result['name']}（{type(error).__name__}）")
        snapshot = copy.deepcopy(store.state)
    digest = hashlib.sha256()
    for name in ("api/application.py", "memory/learning.py", "memory/context.py", "memory/recall.py", "memory/governance.py", "memory/rollback.py", "ai/agent.py", "ai/provider.py", "evaluation/workflow.py"):
        digest.update((PACKAGE_ROOT / name).read_bytes())
    digest.update(lunar_gateway.implementation_fingerprint().encode())
    return {"schemaVersion": 1, "kind": "chat_flow", "createdAt": datetime.now(timezone(timedelta(hours=8))).isoformat(),
            "mode": mode, "suiteVersion": "chat-flow-2026-11-06.3", "suiteHash": hashlib.sha256((PREFERENCE + UPDATE + RESTORE).encode()).hexdigest(),
            "sourceHash": digest.hexdigest(), "model": provider.model if provider else agent.public()["model"],
            "modelCalls": provider.calls if provider else 0, "elapsedMs": round((monotonic() - started) * 1000),
            "summary": summarize(driver.results), "results": driver.results, "workflowState": snapshot,
            "chatLabels": driver.chat_labels, "qualityConclusion": "not_established",
            "scope": "实际ASGI聊天接口、SSE、后台任务与SQLite；非浏览器或独立TCP服务器测试；未预置记忆"}


def workflow_markdown(report):
    lines = ["# 真实聊天流程回归报告", "", f"模式：{'真实模型' if report['mode'] == 'live' else '离线流程替身，模型未测'}。调用模型 {report['modelCalls']} 次。", "",
             "本轮从空白独立数据库开始，记忆全部由聊天接口后的后台观察产生，未预置有效记忆。通过实际 ASGI 接口与 SSE 流运行，不包含浏览器或独立 TCP 服务器测试。", "",
             "已通过的检查只说明这些场景中的程序状态与机械格式符合预期，事实正确性和整体质量仍需复核。", "",
             "| 步骤 | 场景 | 检查结果 |", "|---|---|---|"]
    for result in report["results"]:
        lines.append(f"| {result['id']} | {result['name']} | {'通过' if result.get('passed') else '失败'} |")
    for result in report["results"]:
        lines += ["", f"## {result['name']}", ""]
        if result.get("input"):
            lines += ["### 用户输入", "", fenced(result["input"]), ""]
        if result.get("assistant"):
            assistant = result["assistant"]
            lines += ["### 实际回答", "", fenced(assistant["content"]), "",
                      "### 后台学习结果", "", fenced(json.dumps(assistant.get("autoMemory"), ensure_ascii=False, indent=2)), "",
                      "### 本轮实际注入记忆", "", fenced(json.dumps(assistant.get("trace", {}).get("memoryPolicy", {}), ensure_ascii=False, indent=2)), ""]
        if result.get("rollback"):
            lines += ["### 实际撤销结果", "", fenced(json.dumps(result["rollback"], ensure_ascii=False, indent=2)), ""]
        for item in result["checks"]:
            lines.append(f"- {'通过' if item['passed'] else '失败'}：{item['stage']} / {item['name']}（{item['evidence']}）")
        if result.get("error"):
            lines += ["", f"运行错误类型：`{result['error']}`。之后的依赖步骤未执行，不视为通过。"]
    return "\n".join(lines) + "\n"
