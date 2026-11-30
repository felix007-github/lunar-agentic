"""Shape saved search evidence for the existing conversation flow viewer."""

import hashlib
import json


def record(result):
    checks = result.get("evaluation", {}).get("checks", [])
    reasons = ["程序检查未通过：" + item["label"] for item in checks if item.get("passed") is False]
    if result.get("kind") == "error" or any(
        step.get("status") == "error" for step in result.get("trace", [])
    ):
        reasons.append("本轮执行出现错误，需核对失败步骤。")
    if result.get("traceCoverage", "complete") != "complete":
        reasons.append("执行轨迹不完整，需核查缺失记录。")
    turn = {
        "requestId": result["id"],
        "userMessageId": "user",
        "assistantMessageId": "answer",
        "coverage": result.get("traceCoverage", "complete"),
        "model": result.get("model", {}).get("model", "未记录"),
        "workflowVersion": result["skillId"],
        "steps": result.get("trace", []),
    }
    if "execution" in result:
        turn["execution"] = result["execution"]
    return {
        "id": result["id"],
        "title": result["task"]["title"] + " · " + result["skillId"],
        "source": {"kind": "agent_run", "recordId": result["id"]},
        "revision": 0,
        "fingerprint": hashlib.sha256(
            json.dumps(result, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest(),
        "importedAt": result["createdAt"],
        "collection": {
            "conversationId": result.get("conversationId"),
            "category": "problem" if reasons else "recorded",
            "label": "执行问题线索" if reasons else "已保存的执行记录",
            "reasons": reasons,
        },
        "messages": [
            {"id": "user", "role": "user", "content": result["task"]["question"]},
            {"id": "answer", "role": "assistant", "content": result["text"]},
        ],
        "turns": [turn],
    }


def summary(result):
    value = record(result)
    return {key: item for key, item in value.items() if key not in ("messages", "turns")}
