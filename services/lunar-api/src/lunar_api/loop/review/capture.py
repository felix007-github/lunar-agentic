"""Adapt only actually saved local snapshots; never invent search calls or timings."""
import copy
import hashlib
import json

from lunar_api.loop.core.protocol import ServiceError


def capture_chat(chat):
    messages = [{"id": m["id"], "role": m["role"], "content": m["content"]} for m in chat["messages"]
                if m["role"] in ("user", "assistant") and m.get("content", "").strip()]
    if not any(m["role"] == "assistant" for m in messages):
        raise ServiceError(400, "该会话尚无可审核的助手回复。")
    turns, latest_user = [], None
    originals = {m["id"]: m for m in chat["messages"]}
    for message in messages:
        if message["role"] == "user":
            latest_user = message
            continue
        if not latest_user:
            continue
        answer = originals[message["id"]]
        trace = answer.get("trace") or {}
        steps = []
        summary = trace.get("summaryTask") or {}
        if trace.get("recall") is not None:
            steps.append({"id": "recall", "kind": "memory", "name": "已保存的记忆召回快照", "status": "success", "durationMs": trace["recall"].get("elapsedMs"),
                          "input": {"question": latest_user["content"], "memoryPolicy": trace.get("memoryPolicy")},
                          "output": {"recall": trace["recall"], "decisions": trace.get("memoryDecisions"), "memories": trace.get("memories")}})
        for index, step in enumerate(summary.get("workflowTrace") or []):
            # Generation is represented below once, alongside its saved prompt and answer.
            if step.get("tool") == "generate":
                continue
            steps.append({"id": f"workflow-{index}", "kind": step.get("tool", "tool"), "name": step.get("label") or step.get("tool", "已记录工具"),
                          "status": "skipped" if step.get("status") == "skipped" else "success" if step.get("status") == "done" else "error",
                          "durationMs": step.get("elapsedMs"), "input": None, "output": copy.deepcopy(step)})
        if trace.get("messages"):
            steps.append({"id": "generation", "kind": "generation", "name": "已保存的模型请求与回答", "status": "success" if answer.get("status") == "complete" else "error",
                          "durationMs": None, "input": {"messages": trace["messages"]}, "output": {"content": answer["content"], "status": answer.get("status"), "checks": summary.get("evaluation")}})
        turns.append({"requestId": "local-answer:"+message["id"], "userMessageId": latest_user["id"], "assistantMessageId": message["id"],
                      "coverage": "partial" if steps else "missing", "model": answer.get("model") or "未记录",
                      "workflowVersion": summary.get("strategyId") or ("memory-v"+str(trace["version"]) if "version" in trace else "未记录"), "steps": steps})
    raw = {"schemaVersion": 1, "title": chat["title"], "taskType": "本地案件总结" if any(m.get("trace", {}).get("summaryTask") for m in chat["messages"]) else "本地 AI 对话", "messages": messages, "turns": turns}
    digest = hashlib.sha256(json.dumps(raw, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:20]
    raw["source"] = {"platform": "本地 RSI + Memory", "recordId": chat["id"]+":"+digest, "kind": "local_chat"}
    return raw
