import copy
import json
import re

from lunar_api.loop.core.protocol import ServiceError, required_text

ISSUES = {"retrieval_scope": "检索范围错误", "retrieval_missing": "漏检关键资料", "evidence_selection": "资料选择不当",
          "citation": "引用与回答不符", "memory": "记忆使用不当", "generation": "答案生成问题", "trace_missing": "执行记录缺失", "other": "其他"}
VERDICTS = {"pass": "通过", "issue": "有问题", "insufficient": "信息不足"}


def fail(message):
    raise ServiceError(400, message)


def identifier(value, label):
    return required_text(value, label, 160)


def validate_execution(value):
    if (not isinstance(value, dict) or set(value) != {"engine", "graph", "version"}
            or value.get("engine") != "langgraph" or value.get("graph") != "legal-search/v1"
            or not isinstance(value.get("version"), str)
            or not re.fullmatch(r"[0-9][A-Za-z0-9.+!_-]{0,79}", value["version"])):
        fail("搜索执行器信息无效。")
    return copy.deepcopy(value)


def validate_record(value):
    if not isinstance(value, dict) or value.get("schemaVersion") != 1:
        fail("请导入 schemaVersion=1 的单条会话记录。")
    try:
        size = len(json.dumps(value, ensure_ascii=False, allow_nan=False))
    except (TypeError, ValueError, RecursionError) as error:
        raise ServiceError(400, "日志必须是有限数值的有效 JSON。") from error
    if size > 350_000:
        raise ServiceError(413, "单条审核记录过长，最多 350000 字符。")
    source = value.get("source")
    if not isinstance(source, dict) or source.get("kind") not in ("imported", "synthetic", "local_chat", "agent_run"):
        fail("source.kind 必须为 imported、synthetic、local_chat 或 agent_run。")
    source = {"platform": required_text(source.get("platform"), "来源平台", 120),
              "recordId": identifier(source.get("recordId"), "来源记录 ID"), "kind": source["kind"]}
    messages, turns = value.get("messages"), value.get("turns", [])
    if not isinstance(messages, list) or not 2 <= len(messages) <= 100:
        fail("会话需包含 2—100 条消息。")
    clean_messages, message_ids = [], set()
    for item in messages:
        if not isinstance(item, dict) or item.get("role") not in ("user", "assistant"):
            fail("消息角色仅支持 user 和 assistant。")
        mid = identifier(item.get("id"), "消息 ID")
        if mid in message_ids:
            fail("消息 ID 不能重复。")
        message_ids.add(mid)
        clean_messages.append({"id": mid, "role": item["role"], "content": required_text(item.get("content"), "消息正文", 30000)})
    if not isinstance(turns, list) or len(turns) > 50:
        fail("turns 必须是最多 50 轮的数组。")
    by_id = {m["id"]: (i, m) for i, m in enumerate(clean_messages)}
    clean_turns, request_ids, linked_answers = [], set(), set()
    for turn in turns:
        if not isinstance(turn, dict):
            fail("请求轨迹结构无效。")
        request_id = identifier(turn.get("requestId"), "请求 ID")
        if request_id in request_ids:
            fail("请求 ID 不能重复。")
        request_ids.add(request_id)
        user = by_id.get(identifier(turn.get("userMessageId"), "用户消息 ID"))
        answer = by_id.get(identifier(turn.get("assistantMessageId"), "助手消息 ID"))
        if not user or not answer or user[1]["role"] != "user" or answer[1]["role"] != "assistant" or user[0] >= answer[0]:
            fail("请求必须关联会话中先出现的用户消息和后出现的助手消息。")
        if answer[1]["id"] in linked_answers:
            fail("同一助手消息只能关联一个请求。")
        linked_answers.add(answer[1]["id"])
        coverage = turn.get("coverage", "partial")
        if coverage not in ("complete", "partial", "missing"):
            fail("coverage 必须为 complete、partial 或 missing。")
        steps = turn.get("steps", [])
        if not isinstance(steps, list) or len(steps) > 100 or (coverage == "complete" and not steps) or (coverage == "missing" and steps):
            fail("执行步骤最多 100 条；完整记录不能为空，缺失记录不能携带步骤。")
        cleaned, step_ids = [], set()
        for step in steps:
            if not isinstance(step, dict):
                fail("步骤结构无效。")
            sid = identifier(step.get("id"), "步骤 ID")
            if sid in step_ids:
                fail("同一请求中的步骤 ID 不能重复。")
            step_ids.add(sid)
            if step.get("status") not in ("success", "error", "skipped"):
                fail("步骤状态必须为 success、error 或 skipped。")
            duration = step.get("durationMs")
            if duration is not None and (type(duration) not in (int, float) or not 0 <= duration <= 86400000):
                fail("步骤耗时无效。")
            cleaned.append({"id": sid, "kind": required_text(step.get("kind"), "步骤类型", 80),
                            "name": required_text(step.get("name"), "步骤名称", 160), "status": step["status"],
                            "durationMs": duration, "input": copy.deepcopy(step.get("input")), "output": copy.deepcopy(step.get("output"))})
        clean_turns.append({"requestId": request_id, "userMessageId": user[1]["id"], "assistantMessageId": answer[1]["id"],
                            "coverage": coverage, "model": str(turn.get("model") or "未记录")[:160],
                            "workflowVersion": str(turn.get("workflowVersion") or "未记录")[:160], "steps": cleaned})
        if "execution" in turn:
            clean_turns[-1]["execution"] = validate_execution(turn["execution"])
    return {"schemaVersion": 1, "source": source, "title": required_text(value.get("title"), "会话标题", 200),
            "taskType": required_text(value.get("taskType"), "任务类型", 120), "messages": clean_messages, "turns": clean_turns}


def validate_review(value, record):
    verdict = value.get("verdict")
    if not isinstance(verdict, str) or verdict not in VERDICTS:
        fail("请选择通过、有问题或信息不足。")
    issues = value.get("issues", [])
    if not isinstance(issues, list) or len(issues) > len(ISSUES) or any(not isinstance(i, str) or i not in ISSUES for i in issues):
        fail("问题类型无效。")
    targets = value.get("targets", [])
    allowed = {(t["requestId"], s["id"]) for t in record["turns"] for s in t["steps"]}
    clean_targets = []
    if not isinstance(targets, list) or len(targets) > 100:
        fail("标记步骤无效。")
    for target in targets:
        if not isinstance(target, dict) or not isinstance(target.get("requestId"), str) or not isinstance(target.get("stepId"), str) or (target["requestId"], target["stepId"]) not in allowed:
            fail("标记步骤不属于这条会话。")
        if target not in clean_targets:
            clean_targets.append({"requestId": target["requestId"], "stepId": target["stepId"]})
    def note(key, maximum=6000):
        text = value.get(key, "")
        if not isinstance(text, str) or len(text) > maximum:
            fail("审核说明过长或格式无效。")
        return text.strip()
    review = {"verdict": verdict, "reviewer": required_text(value.get("reviewer"), "审核人", 80),
              "issues": list(dict.fromkeys(issues)), "targets": clean_targets,
              "evidence": note("evidence"), "suggestion": note("suggestion"), "expectedBehavior": note("expectedBehavior")}
    if verdict == "pass" and (issues or targets):
        fail("通过的记录不能同时标记问题类型或问题步骤。")
    if verdict == "issue" and (not issues or not review["evidence"]):
        fail("有问题的记录需填写问题类型和判断依据。")
    if verdict == "insufficient" and not review["evidence"]:
        fail("请说明缺少哪些信息。")
    return review
