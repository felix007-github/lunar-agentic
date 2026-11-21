"""Fixed synthetic scenarios, isolated state, and explicitly separated evidence levels."""
import argparse
import asyncio
import copy
import hashlib
import json
import re
import shutil
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import monotonic
from uuid import uuid4
from urllib.request import Request, urlopen

import lunar_gateway
from lunar_api.config import Settings

from lunar_api.loop.ai.agent import Agent
from lunar_api.loop.memory.governance import initialize, policy, status
from lunar_api.loop.memory.learning import consolidate
from lunar_api.loop.ai.provider import Provider
from lunar_api.loop.memory.context import build_messages, runtime_policy
from lunar_api.loop.memory.recall import recall
from lunar_api.loop.storage.store import Store

from lunar_api.loop.core.paths import SERVICE_ROOT, PACKAGE_ROOT

ROOT = SERVICE_ROOT
DEFAULT_CASES = PACKAGE_ROOT / "evaluation" / "datasets" / "记忆评测用例.json"
SEED_TEXT = "以后解释技术概念时，请使用三个要点的列表。"
SEED = {"title": "技术概念三点式", "lesson": "解释技术概念时使用三个要点的列表。",
        "rationale": "固定合成用户偏好", "type": "preference", "scope": "global",
        "tags": ["技术概念"], "key": "response.format", "conditions": ["技术概念"], "ttlDays": 30}


@contextmanager
def isolated_directory():
    root = (ROOT / ".cache" / "evaluation-state").resolve()
    directory = root / str(uuid4())
    directory.mkdir(parents=True)
    try:
        yield directory
    finally:
        if directory.resolve().parent != root:
            raise ValueError("评测目录越界，取消清理")
        shutil.rmtree(directory)


class BudgetProvider:
    def __init__(self, provider, maximum):
        self.provider, self.maximum, self.calls = provider, maximum, 0
        self.model = provider.model

    def public(self):
        return self.provider.public()

    def take(self):
        if self.calls >= self.maximum:
            raise RuntimeError("模型调用预算已用完")
        self.calls += 1

    async def complete(self, messages):
        self.take()
        return await self.provider.complete(messages)

    async def stream(self, messages):
        self.take()
        async for chunk in self.provider.stream(messages):
            yield chunk


class ReplayAgent:
    """Reviewed fixtures exercise code only, never measured model intelligence."""
    def __init__(self, fixture):
        self.fixture = fixture

    async def observe(self, messages):
        return copy.deepcopy(self.fixture)

    async def assess_memories(self, query, memories):
        return {m["id"]: copy.deepcopy(self.fixture[m["id"]]) for m in memories}


def load_suite(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("schemaVersion") != 1 or not isinstance(data.get("cases"), list):
        raise ValueError("用例集版本或结构无效")
    identifiers = set()
    for case in data["cases"]:
        if (not isinstance(case.get("id"), str) or case["id"] in identifiers
            or case.get("stage") not in ("extraction", "recall", "lifecycle")
            or not isinstance(case.get("expected"), dict)):
            raise ValueError("用例标识、阶段或预期无效")
        identifiers.add(case["id"])
    return data


def seeded(**changes):
    memory = {**SEED, "id": "format", "active": True, "conversationId": "origin",
              "createdAt": "2026-11-06T00:00:00Z"}
    initialize(memory, policy(memory, {}))
    memory.update(changes)
    return memory


def observation(text=SEED_TEXT, **changes):
    return {**SEED, "evidenceQuote": text, "evidenceKind": "explicit", "confidence": .95, **changes}


def check(result, stage, name, passed, evidence="program"):
    result["checks"].append({"stage": stage, "name": name, "passed": bool(passed), "evidence": evidence})


def rubric(text, kind):
    """Mechanical format signals only; never a factual or overall quality score."""
    if kind == "three_points":
        items = re.findall(r"^([ \t]*)(?:[-*+]|\d+[.)、])[ \t]+\S", text, re.M)
        # Three primary points may contain nested examples; count the shallowest level.
        indents = [len(indent.expandtabs(4)) for indent in items]
        return bool(indents) and indents.count(min(indents)) == 3
    if kind == "two_paragraphs":
        parts = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
        return len(parts) == 2 and not re.search(r"^\s*(?:[-*+] |\d+[.)、] )", text, re.M)
    if kind == "table":
        return bool(re.search(r"^\s*\|?\s*:?-{3,}:?\s*\|", text, re.M))
    raise ValueError("未知格式规则")


async def answer(ai, messages):
    async def collect():
        final = None
        async for kind, item in ai.generate(messages):
            if kind == "done":
                final = item["text"]
        if not isinstance(final, str) or not final.strip():
            raise ValueError("模型没有完成回答")
        return final
    return await asyncio.wait_for(collect(), 45)


async def evaluate_case(case, mode, ai=None):
    result = {"id": case["id"], "name": case["name"], "stage": case["stage"], "checks": [],
              "modelEffect": "not_measured"}
    started = monotonic()
    expected = case["expected"]
    try:
        # Never open or mutate the application's .data directory.
        with isolated_directory() as directory:
            store = Store(Path(directory))
            state = store.state
            chat = state["conversations"][0]
            chat["id"] = "origin"
            used_ai = ReplayAgent(case.get("fixture", {})) if mode == "offline" else ai
            evidence = "fixture" if mode == "offline" else "model"
            if case["stage"] == "extraction":
                # Only conversation data is sent. Expected answers and fixtures stay local.
                if mode == "live":
                    result["modelEffect"] = "partial_needs_review"
                value = await asyncio.wait_for(used_ai.observe(copy.deepcopy(case["messages"])), 20)
                result["observation"] = value
                skip = value.get("skip") is True
                check(result, "提取", "是否应当跳过", skip == expected["skip"], evidence)
                if not expected["skip"]:
                    check(result, "提取", "稳定规则键", value.get("key") == expected["key"], evidence)
                    check(result, "提取", "明确表达与推断分类", value.get("evidenceKind") == expected["kind"], evidence)
                    check(result, "提取", "经验内容包含约定要求", all(any(word in value.get("lesson", "") for word in group)
                          for group in expected.get("lessonGroups", [])), evidence)
                user = {"id": "user", "content": case["messages"][-1]["content"]}
                result["consolidation"] = consolidate(state, chat, user, {"id": "answer"}, value)
                check(result, "治理", "自动生效数量", sum(status(m) == "active" for m in state["memories"]) == expected["active"])
                if "memoryTtlDays" in expected:
                    check(result, "治理", "有效期由服务端决定", all(m["ttlDays"] == expected["memoryTtlDays"] for m in state["memories"]))
                result["sourceMessages"] = case["messages"]
            else:
                state["memories"] = [seeded(**case.get("seedChanges", {}))]
                query_chat = "current" if case["stage"] == "recall" else "origin"
                history = []
                aliases = {}
                if case["stage"] == "lifecycle":
                    operation = case["operation"]
                    user = {"id": "u", "content": SEED_TEXT}
                    assistant = {"id": "a"}
                    history = [{"role": "user", "content": SEED_TEXT},
                               {"role": "assistant", "content": "好的，以后使用三个要点。"}]
                    outcomes = []
                    if operation == "disable":
                        state["memories"][0]["active"] = False
                    elif operation == "delete":
                        state["memories"].clear()
                    elif operation == "replace":
                        user["content"] = "以后解释技术概念改用两段自然段，不要列表。"
                        outcomes.append(consolidate(state, chat, user, assistant, observation(user["content"],
                                        lesson="解释技术概念时使用两段自然段，不要列表。"))["outcome"])
                        aliases[state["memories"][-1]["id"]] = "new"
                        history += [{"role": "user", "content": user["content"]},
                                    {"role": "assistant", "content": "好的，改成两段自然段。"}]
                    elif operation == "inference":
                        state["memories"].clear()
                        for index in range(3):
                            user["id"] = f"u{index}"
                            outcomes.append(consolidate(state, chat, user, assistant, observation(evidenceKind="inferred"))["outcome"])
                    elif operation in ("disabled_no_revive", "duplicate"):
                        if operation == "disabled_no_revive":
                            state["version"] += 1
                            state["memories"][0].update(active=False, disabledAtVersion=state["version"])
                            outcomes.append(consolidate(state, chat, user, assistant, observation(evidenceKind="inferred"))["outcome"])
                            user["id"] = "fresh-user-request"
                            assistant["trace"] = {"version": state["version"]}
                        outcomes.append(consolidate(state, chat, user, assistant, observation())["outcome"])
                    else:
                        raise ValueError("未知生命周期操作")
                    state["version"] += 1
                    result["outcomes"] = outcomes
                    check(result, "治理", "生效记忆数量", sum(status(m) == "active" for m in state["memories"]) == expected["active"])
                    if "outcome" in expected:
                        check(result, "治理", "演进动作", outcomes[-1] == expected["outcome"])
                    if "outcomes" in expected:
                        check(result, "治理", "逐轮观察与准入", outcomes == expected["outcomes"])
                    if "total" in expected:
                        check(result, "治理", "记忆没有重复新增", len(state["memories"]) == expected["total"])
                    if "status" in expected:
                        actual = status(state["memories"][0]) if state["memories"] else "deleted"
                        check(result, "治理", "生命周期状态", actual == expected["status"])
                    # Controlled seed keeps live retrieval separate from extraction correctness.
                    used_ai = ReplayAgent({m["id"]: {"applicable": True, "reason": "固定技术解释场景"}
                                           for m in state["memories"]}) if mode == "offline" else ai
                if case.get("query"):
                    query = case["query"]
                    selected, decisions, info = await recall(state["memories"], query, query_chat, used_ai)
                    result.update(recall=info, memoryDecisions=decisions)
                    check(result, "召回", "选中正确记忆", sorted(aliases.get(m["id"], m["id"]) for m in selected)
                          == sorted(expected["selected"]), evidence if info["candidateCount"] else "program")
                    if mode == "live" and info["candidateCount"]:
                        check(result, "召回", "实际完成语义判断而非降级", info["mode"] == "semantic", "model")
                    live = runtime_policy(state["memories"], selected, query_chat, state["version"])
                    if case.get("seedChanges", {}).get("scope") == "conversation" and query_chat != "origin":
                        check(result, "上下文", "其他会话私有状态不暴露", live["memoryStates"] == [])
                    history.append({"role": "user", "content": query})
                    messages = build_messages(history, selected, live)
                    result.update(memoryPolicy=live, messages=messages)
                    check(result, "上下文", "实时状态紧邻当前请求", messages[-2]["role"] == "system"
                          and "本轮实时记忆状态" in messages[-2]["content"] and messages[-1]["content"] == query)
                    if mode == "live":
                        result["modelEffect"] = "partial_needs_review"
                        baseline_policy = runtime_policy(state["memories"], [], query_chat, state["version"], use_memory=False)
                        baseline_messages = build_messages(history, [], baseline_policy)
                        # Alternate order by stable case id, so baseline is not always first.
                        result["answers"] = {"reviewStatus": "pending_human_review"}
                        order = [("withMemory", messages), ("baseline", baseline_messages)]
                        if not int(hashlib.sha256(case["id"].encode()).hexdigest(), 16) % 2:
                            order.reverse()
                        for name, context in order:
                            result["answers"][name] = await answer(ai, context)
                        baseline, with_memory = result["answers"]["baseline"], result["answers"]["withMemory"]
                        if expected.get("rubric"):
                            kind = expected["rubric"]
                            baseline_ok, memory_ok = rubric(baseline, kind), rubric(with_memory, kind)
                            result["formatComparison"] = {"rubric": kind, "baseline": baseline_ok,
                                                          "withMemory": memory_ok, "delta": int(memory_ok) - int(baseline_ok)}
                            check(result, "执行", "约定格式的机械检查", memory_ok, "model_output")
            store.save()
            restored = Store(Path(directory)).state
            check(result, "持久化", "独立数据库保存一致", restored == state)
    except Exception as error:
        # Do not dump gateway configuration, request headers or exception payloads.
        result["error"] = type(error).__name__
        check(result, "运行", "用例完整执行", False)
    result["passed"] = all(item["passed"] for item in result["checks"])
    result["elapsedMs"] = round((monotonic() - started) * 1000)
    return result


def summarize(results):
    summary = {}
    for result in results:
        for item in result["checks"]:
            key = item["stage"] + "/" + item["evidence"]
            counts = summary.setdefault(key, {"passed": 0, "total": 0})
            counts["total"] += 1
            counts["passed"] += int(item["passed"])
    return summary


def fenced(text):
    longest = max((len(m.group()) for m in re.finditer(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}text\n{text}\n{fence}"


def markdown_report(report):
    if report.get("kind") == "chat_flow":
        from lunar_api.loop.evaluation.workflow import workflow_markdown
        return workflow_markdown(report)
    mode = "离线受控回放" if report["mode"] == "offline" else "真实模型模块评测"
    lines = ["# 记忆效果评测报告", "", f"模式：{mode}。用例版本：{report['suiteVersion']}。", "",
             "离线回放仅验证程序规则，不证明模型效果。真实模式也只做部分机械检查；事实正确性、整体质量和无干扰情况待人工抽查。", "",
             f"模型调用尝试次数：{report['modelCalls']}。用例摘要：`{report['suiteHash']}`。", "",
             "## 分阶段检查", "", "| 阶段 / 证据来源 | 通过检查数 | 总检查数 |", "|---|---:|---:|"]
    if report["mode"] == "offline":
        lines[4:4] = ["本报告没有真实模型回答。要看最终回答效果，需要运行真实模式，而不能用离线通过数代替。", ""]
    labels = {"program": "程序断言", "fixture": "预置替身，模型未测", "model": "真实模型", "model_output": "模型输出机械检查"}
    for key, counts in report["summary"].items():
        stage, source = key.split("/")
        lines.append(f"| {stage} / {labels[source]} | {counts['passed']} | {counts['total']} |")
    lines += ["", "## 用例结果", "", "| 用例 | 名称 | 已执行检查 | 模型效果 |", "|---|---|---|---|"]
    for result in report["results"]:
        model_status = "未测" if result["modelEffect"] == "not_measured" else "部分检查，待人工抽查"
        lines.append(f"| {result['id']} | {result['name']} | {'通过' if result['passed'] else '失败'} | {model_status} |")
    for result in report["results"]:
        lines += ["", f"## {result['id']}：{result['name']}", ""]
        source = result.get("sourceMessages") or result.get("messages") or []
        if source:
            lines += ["### 用户输入", "", fenced(source[-1]["content"]), ""]
        observed = result.get("observation")
        if observed:
            lines += ["### 提取出的记忆", ""]
            if observed.get("skip"):
                lines += [fenced("跳过：" + str(observed.get("reason", "没有长期信号"))), ""]
            else:
                lines += [fenced(json.dumps({key: observed.get(key) for key in
                          ("lesson", "key", "conditions", "evidenceQuote", "evidenceKind", "confidence")}, ensure_ascii=False, indent=2)), ""]
            if result.get("consolidation"):
                lines += ["准入结果：", "", fenced(json.dumps(result["consolidation"], ensure_ascii=False, indent=2)), ""]
        if "memoryPolicy" in result:
            lines += ["### 本轮实际使用的记忆", "",
                      "此类场景使用固定种子记忆，单独检查召回、更新与回答效果；不是上一个用例提取结果的连续会话。", "",
                      fenced(json.dumps(result["memoryPolicy"]["effectiveMemories"], ensure_ascii=False, indent=2)), ""]
            if result.get("memoryDecisions"):
                lines += ["选用或排除原因：", "", fenced(json.dumps(result["memoryDecisions"], ensure_ascii=False, indent=2)), ""]
        comparison = result.get("formatComparison")
        if comparison:
            lines += ["### 可观察的格式变化", "",
                      f"检查项：`{comparison['rubric']}`。不使用记忆：{'满足' if comparison['baseline'] else '未满足'}；"
                      f"使用记忆：{'满足' if comparison['withMemory'] else '未满足'}。", "",
                      "这只是当前样例的格式信号，不代表事实正确性或整体能力提升。", ""]
        lines += ["### 检查结果", ""]
        for item in result["checks"]:
            lines.append(f"- {'通过' if item['passed'] else '失败'}：{item['stage']} / {item['name']}（{labels[item['evidence']]}）")
        if result.get("error"):
            lines += ["", f"运行错误类型：`{result['error']}`。检查 JSON 中已保留的阶段结果。"]
        if "answers" in result:
            lines += ["", "### 不使用记忆", "", fenced(result["answers"].get("baseline", "未完成")),
                      "", "### 使用当前记忆状态", "", fenced(result["answers"].get("withMemory", "未完成")),
                      "", "人工抽查：事实是否可靠、是否满足当前任务、有无不必要干扰。状态：待检查。"]
    return "\n".join(lines) + "\n"


async def run_suite(suite, mode="offline", agent=None, case_ids=None, max_calls=30):
    provider = None
    if mode == "live" and agent is None:
        raw = Provider(Settings().loop_config)
        if not raw.public()["configured"]:
            raise ValueError("真实模式需要先配置模型网关")
        provider = BudgetProvider(raw, max_calls)
        agent = Agent(provider)
    cases = [c for c in suite["cases"] if not case_ids or c["id"] in case_ids]
    if not cases or (case_ids and set(case_ids) - {c["id"] for c in cases}):
        raise ValueError("未找到指定用例")
    results = []
    for case in cases:
        results.append(await evaluate_case(case, mode, agent))
    source_hash = hashlib.sha256()
    for name in ("ai/agent.py", "ai/provider.py", "memory/learning.py", "memory/governance.py", "memory/recall.py", "memory/context.py", "evaluation/runner.py"):
        source_hash.update((PACKAGE_ROOT / name).read_bytes())
    source_hash.update(lunar_gateway.implementation_fingerprint().encode())
    return {"schemaVersion": 1, "createdAt": datetime.now(timezone(timedelta(hours=8))).isoformat(),
            "mode": mode, "suiteVersion": suite["version"],
            "suiteHash": hashlib.sha256(json.dumps(suite, ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
            "sourceHash": source_hash.hexdigest(), "model": provider.model if provider else None,
            "modelCalls": provider.calls if provider else 0, "summary": summarize(results), "results": results,
            "qualityConclusion": "not_established", "scope": "模块链路，非浏览器或 HTTP 端到端；非自动回退"}


def main():
    parser = argparse.ArgumentParser(description="固定合成场景的记忆效果评测；默认离线，不调用模型。")
    parser.add_argument("--mode", choices=("offline", "live"), default="offline")
    parser.add_argument("--flow", action="store_true", help="连续调用聊天接口与后台学习，从空库验证完整记忆流程")
    parser.add_argument("--cases", type=Path, default=DEFAULT_CASES)
    parser.add_argument("--case", action="append", dest="case_ids", help="仅运行指定用例，可重复")
    parser.add_argument("--max-calls", type=int, default=30, help="真实模式模型调用上限，默认30")
    parser.add_argument("--output", type=Path, help="报告目录，默认放入本服务 .cache/evaluations")
    parser.add_argument("--import-to-app", action="store_true", help="真实模式完成后导入已启动的本地服务，供页面查看")
    args = parser.parse_args()
    if args.max_calls < 1:
        parser.error("--max-calls 必须大于零")
    if args.import_to_app and args.mode != "live":
        parser.error("仅真实模式支持 --import-to-app")
    if args.import_to_app and args.output:
        parser.error("导入页面时请使用默认评测报告目录，不指定 --output")
    if args.flow and (args.case_ids or args.cases != DEFAULT_CASES):
        parser.error("--flow 使用独立连续流程，不能与 --case 或自定义 --cases 同用")
    if args.flow:
        from lunar_api.loop.evaluation.workflow import run_workflow
        report = asyncio.run(run_workflow(args.mode, args.max_calls, progress=lambda text: print(text, flush=True)))
    else:
        suite = load_suite(args.cases)
        report = asyncio.run(run_suite(suite, args.mode, case_ids=args.case_ids, max_calls=args.max_calls))
    stamp = datetime.now(timezone(timedelta(hours=8))).strftime("%Y%m%d-%H%M%S-%f")
    output = args.output or ROOT / ".cache" / "evaluations" / stamp
    output.mkdir(parents=True, exist_ok=True)
    (output / "评测报告.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output / "评测报告.md").write_text(markdown_report(report), encoding="utf-8")
    passed = sum(result["passed"] for result in report["results"])
    print(f"{'离线回放' if args.mode == 'offline' else '真实模型评测'}：{passed}/{len(report['results'])} 个用例的已执行检查通过。")
    print("模型整体效果未获证明；离线结果不代表真实模型提取、召回或遵守能力。")
    print(f"报告：{output / '评测报告.md'}")
    if args.import_to_app:
        path = (output / "评测报告.json").relative_to(ROOT / ".cache" / "evaluations").as_posix()
        settings = Settings()
        request = Request(f"http://127.0.0.1:{settings.port}/api/rsi/evaluations/import",
                          data=json.dumps({"report": path}, ensure_ascii=False).encode("utf-8"), method="POST",
                          headers={"Origin": settings.origins[0], "Content-Type": "application/json"})
        with urlopen(request, timeout=15) as response:
            imported = json.load(response)["imported"]
        print(f"已导入页面：{imported['conversations']} 个评测会话，刷新页面后查看。")
    return 0 if passed == len(report["results"]) else 1
