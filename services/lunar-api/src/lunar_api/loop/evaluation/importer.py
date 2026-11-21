"""Import real evaluation artifacts as isolated demo chats, never rerun the model."""
import copy
import json
from uuid import NAMESPACE_URL, uuid5

from lunar_api.loop.core.protocol import ServiceError, validate_lesson
from lunar_api.loop.memory.governance import initialize, policy, record
from lunar_api.loop.memory.context import build_messages
from lunar_api.loop.evaluation.runner import SEED, SEED_TEXT
from lunar_api.loop.storage.store import now


def prepare_import(state, report, source):
    if report.get("kind") == "chat_flow":
        return prepare_flow_import(state, report, source)
    if (report.get("schemaVersion") != 1 or report.get("mode") != "live"
        or not isinstance(report.get("results"), list) or not report.get("model")):
        raise ServiceError(400, "仅允许导入真实模型评测报告。")
    identity = f"{report.get('createdAt')}:{report.get('suiteHash')}"
    chats, memories, proposals = [], [], []
    existing = {c["id"] for c in state["conversations"]}
    for case in report["results"]:
        if not isinstance(case.get("id"), str):
            raise ServiceError(400, "报告用例标识无效。")
        def identifier(part):
            return str(uuid5(NAMESPACE_URL, f"rsi-evaluation:{identity}:{case['id']}:{part}"))
        chat_id = identifier("chat")
        if chat_id in existing:
            continue
        observation = case.get("observation")
        answers = case.get("answers", {})
        extraction = case.get("stage") == "extraction"
        if extraction:
            if not observation or observation.get("skip") or case.get("consolidation", {}).get("outcome") != "created":
                continue
        elif not all(isinstance(answers.get(k), str) and answers[k].strip() for k in ("baseline", "withMemory")):
            continue
        meta = {"report": source, "caseId": case["id"], "source": "live_evaluation"}
        chat = {"id": chat_id, "title": "评测 · " + case["name"][:30], "createdAt": now(),
                "messages": [], "evaluation": meta}
        def message(role, content, part, label):
            item = {"id": identifier(part), "role": role, "content": content, "status": "complete",
                    "evaluation": {**meta, "label": label}, "model": report["model"]}
            if role == "assistant":
                item.update(memoryIds=[], trace={"messages": [], "memories": [], "evaluation": meta})
            chat["messages"].append(item)
            return item
        def add_memory(lesson, quote, source_message, part):
            if not isinstance(quote, str) or not quote.strip() or quote not in source_message["content"]:
                raise ServiceError(400, "评测记忆原文证据与来源消息不一致。")
            lesson = validate_lesson(lesson)
            memory = {**lesson, "scope": "conversation", "id": identifier(part), "active": True,
                      "conversationId": chat_id, "createdAt": now(), "sourceProposalId": identifier("proposal"),
                      "evaluation": {**meta, "originalScope": lesson["scope"]},
                      "evidence": {"source": "evaluation_result" if extraction else "evaluation_seed",
                                   "conversationId": chat_id, "messageId": source_message["id"],
                                   "quote": quote, "kind": observation.get("evidenceKind", "inferred") if extraction else "explicit", "quoteVerified": True}}
            initialize(memory, policy(lesson, {}))
            record(memory, "evaluation_imported", report=source)
            memories.append(memory)
            return memory
        if extraction:
            source_message = message("user", case["sourceMessages"][-1]["content"], "input", "真实提取场景的用户输入")
            memory = add_memory(observation, observation["evidenceQuote"], source_message, "memory")
            output = message("assistant", "### 观察器实际提取结果\n\n```json\n"
                             + json.dumps(observation, ensure_ascii=False, indent=2) + "\n```",
                             "extraction", "真实观察器结果 · 此条不是聊天生成回答")
            output["autoMemory"] = {"status": "done", "outcome": "created"}
            output["trace"].update(messages=copy.deepcopy(case["sourceMessages"]),
                                   evaluation={**meta, "contextSource": "观察器输入数据；不是完整聊天生成请求"})
            current = memory
        else:
            history = [m for m in case["messages"][:-1] if m["role"] == "user"]
            # Fixed historical user inputs are marked as seeds, not invented model replies.
            if not history:
                history = [{"content": SEED_TEXT}]
            sources = [message("user", item["content"], f"seed-{i}", "评测预置偏好或历史") for i, item in enumerate(history)]
            selected = case.get("memoryPolicy", {}).get("effectiveMemories", [])
            current = None
            for i, item in enumerate(selected):
                lesson = {**SEED, "lesson": item["lesson"], "key": item["key"],
                          "title": "评测 · " + case["name"]}
                current = add_memory(lesson, sources[-1]["content"], sources[-1], f"memory-{i}")
            if case["id"] == "lifecycle_replace" and current:
                old = add_memory(SEED, sources[0]["content"], sources[0], "previous-memory")
                old.update(active=False, replacedBy=current["id"])
                record(old, "superseded", replacementId=current["id"])
            query = case["messages"][-1]["content"]
            for variant, label in (("baseline", "不使用记忆 · 真实回答"), ("withMemory", "使用最新记忆 · 真实回答")):
                message("user", query, variant + "-question", label.replace("真实回答", "同题对照"))
                output = message("assistant", answers[variant], variant, label)
                baseline_policy = copy.deepcopy(case.get("memoryPolicy", {}))
                baseline_policy.update(useMemory=False, effectiveMemories=[])
                for item in baseline_policy.get("memoryStates", []):
                    item["effectiveThisTurn"] = False
                baseline_history = [m for m in case["messages"] if m["role"] in ("user", "assistant")]
                output["trace"].update(messages=copy.deepcopy(case["messages"]) if variant == "withMemory" else build_messages(baseline_history, [], baseline_policy),
                                       memoryDecisions=copy.deepcopy(case.get("memoryDecisions", [])) if variant == "withMemory" else [],
                                       memoryPolicy=copy.deepcopy(case.get("memoryPolicy")) if variant == "withMemory" else baseline_policy,
                                       evaluation={**meta, "contextSource": "报告保存的原始请求" if variant == "withMemory" else "按评测规则重建的基线请求，原报告未单独保存基线请求"})
                if variant == "withMemory" and current:
                    output["memoryIds"] = [current["id"]]
                    output["trace"]["memories"] = [{**{k: current[k] for k in ("id", "title", "lesson", "type", "scope")},
                                                   "reason": "真实评测报告中选用；导入后隔离至本会话"}]
        if current:
            proposals.append({"id": identifier("proposal"), "automatic": True, "activated": True,
                              "conversationId": chat_id, "messageId": output["id"], "feedback": current["evidence"]["quote"],
                              "lesson": {k: current[k] for k in ("title", "lesson", "rationale", "type", "scope", "tags", "key", "conditions", "ttlDays")},
                              "evidence": copy.deepcopy(current["evidence"]), "confidence": observation.get("confidence", 0) if extraction else 0,
                              "supportCount": 1, "outcome": "created" if extraction else "replaced" if case["id"] == "lifecycle_replace" else "created",
                              "reason": "导入已完成的真实评测；" + ("记忆来自真实观察模型。" if extraction else "记忆为受控种子，回答来自真实模型；不代表连续学习效果。"),
                              "memoryId": current["id"], "createdAt": now(), "judgment": {"passed": False}, "evaluation": meta})
        chats.append(chat)
        existing.add(chat_id)
    if (len(state["conversations"]) + len(chats) > 100 or len(state["memories"]) + len(memories) > 100
        or len(state["proposals"]) + len(proposals) > 100):
        raise ServiceError(400, "导入后将超过演示会话或记忆容量，请先清理数据。")
    return {"conversations": chats, "memories": memories, "proposals": proposals}


def prepare_flow_import(state, report, source):
    """Keep actual continuous chat records and original traces as auditable snapshots."""
    if report.get("mode") != "live" or report.get("schemaVersion") != 1 or not report.get("model"):
        raise ServiceError(400, "仅允许导入真实模型流程记录。")
    snapshot = report.get("workflowState")
    if not isinstance(snapshot, dict) or any(not isinstance(snapshot.get(k), list) for k in ("conversations", "memories", "proposals")):
        raise ServiceError(400, "流程报告缺少完整数据库快照。")
    identity = f"flow:{report.get('createdAt')}:{report.get('sourceHash')}"
    ids = {item["id"]: str(uuid5(NAMESPACE_URL, f"{identity}:{item['id']}"))
           for key in ("conversations", "memories", "proposals") for item in snapshot[key]}
    ids.update({m["id"]: str(uuid5(NAMESPACE_URL, f"{identity}:{m['id']}"))
                for c in snapshot["conversations"] for m in c["messages"]})
    plan = {key: [] for key in ("conversations", "memories", "proposals")}
    meta = {"report": source, "source": "live_chat_flow", "caseId": "chat_flow"}
    for chat in snapshot["conversations"]:
        item = copy.deepcopy(chat)
        item["id"] = ids[chat["id"]]
        item["title"] = "回归 · " + report.get("chatLabels", {}).get(chat["id"], "会话") + " · " + chat["title"][:20]
        item["evaluation"] = meta.copy()
        for message in item["messages"]:
            original_id = message["id"]
            message["id"] = ids[original_id]
            message["evaluation"] = {**meta, "label": "完整聊天流程 · 原始记录"}
            message["memoryIds"] = [ids.get(value, value) for value in message.get("memoryIds", [])]
            if message.get("autoMemory", {}).get("proposalId"):
                message["autoMemory"]["proposalId"] = ids.get(message["autoMemory"]["proposalId"], message["autoMemory"]["proposalId"])
            if message.get("autoMemory", {}).get("status") in ("pending", "processing"):
                message["autoMemory"] = {"status": "skipped", "reason": "导入中断流程的快照，不重新调度模型。"}
            if message.get("trace"):
                # The actual prompt stays unchanged. Display references map to imported cards.
                message["trace"]["evaluation"] = {**meta, "contextSource": "原始连续流程请求；页面记忆为会话隔离副本"}
                for memory in message["trace"].get("memories", []):
                    memory["id"] = ids.get(memory["id"], memory["id"])
        plan["conversations"].append(item)
    for memory in snapshot["memories"]:
        item = copy.deepcopy(memory)
        item["id"] = ids[memory["id"]]
        item["conversationId"] = ids[memory["conversationId"]]
        item["evaluation"] = {**meta, "originalScope": memory["scope"]}
        item["scope"] = "conversation"
        for key in ("sourceProposalId", "replacedBy"):
            if item.get(key):
                item[key] = ids.get(item[key], item[key])
        for entry in item.get("events", []):
            for key in ("messageId", "proposalId", "replacementId"):
                if entry.get(key):
                    entry[key] = ids.get(entry[key], entry[key])
        for key in ("conversationId", "messageId", "answerId"):
            if item.get("evidence", {}).get(key):
                item["evidence"][key] = ids.get(item["evidence"][key], item["evidence"][key])
        plan["memories"].append(item)
    for proposal in snapshot["proposals"]:
        item = copy.deepcopy(proposal)
        for key in ("id", "conversationId", "messageId", "memoryId"):
            if item.get(key):
                item[key] = ids.get(item[key], item[key])
        for key in ("conversationId", "messageId", "answerId"):
            if item.get("evidence", {}).get(key):
                item["evidence"][key] = ids.get(item["evidence"][key], item["evidence"][key])
        item["evaluation"] = meta.copy()
        if item.get("lesson"):
            item["evaluation"]["originalScope"] = item["lesson"]["scope"]
            item["lesson"]["scope"] = "conversation"
        item["reason"] = "真实完整聊天流程回归的原始学习记录。" + item.get("reason", "")
        plan["proposals"].append(item)
    for key in plan:
        existing = {item["id"] for item in state[key]}
        plan[key] = [item for item in plan[key] if item["id"] not in existing]
        if len(state[key]) + len(plan[key]) > 100:
            raise ServiceError(400, "流程记录导入后超过演示容量，请先清理数据。")
    return plan
