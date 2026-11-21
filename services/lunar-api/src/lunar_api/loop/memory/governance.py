"""Deterministic lifecycle and admission rules for the memory governance MVP."""
import hashlib
import re
import unicodedata
from datetime import datetime, timedelta, timezone

from lunar_api.loop.core.protocol import ServiceError
from lunar_api.loop.memory.matters import visible


def utcnow():
    return datetime.now(timezone.utc)


def timestamp(value):
    return value.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def normalized(text):
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", text).casefold()).strip()


def status(memory, at=None):
    if memory.get("rolledBackAt"):
        return "rolled_back"
    if memory.get("replacedBy"):
        return "superseded"
    if memory.get("governanceVersion") != 1:
        return "unreviewed"
    try:
        expiry = datetime.fromisoformat(memory["expiresAt"].replace("Z", "+00:00"))
        if expiry.tzinfo is None or expiry <= (at or utcnow()):
            return "expired"
    except (KeyError, ValueError, TypeError):
        return "unreviewed"
    return "active" if memory["active"] else "disabled"


def policy(lesson, supplied):
    fallback = "custom." + hashlib.sha256(lesson["title"].encode()).hexdigest()[:12]
    key = supplied.get("key", lesson.get("key", fallback))
    conditions = supplied.get("conditions", lesson.get("conditions", lesson.get("tags", [])))
    ttl = supplied.get("ttlDays", lesson.get("ttlDays", 30))
    if not isinstance(key, str) or not re.fullmatch(r"[a-z][a-z0-9_.:-]{1,63}", key):
        raise ServiceError(400, "规则键需为 2—64 位小写英文、数字或 . _ : -。")
    if (not isinstance(conditions, list) or not 1 <= len(conditions) <= 6
        or any(not isinstance(word, str) or not word.strip() or len(word) > 32 for word in conditions)):
        raise ServiceError(400, "请提供 1—6 个适用词；所有任务通用时填写 *。")
    conditions = sorted(set(word.strip().casefold() for word in conditions))
    if "*" in conditions and len(conditions) != 1:
        raise ServiceError(400, "通用条件 * 不能与其他适用词混用。")
    if type(ttl) is not int or not 1 <= ttl <= 365:
        raise ServiceError(400, "有效期需为 1—365 天。")
    if re.search(r"sk-[a-zA-Z0-9_-]{12,}|-----BEGIN [A-Z ]*PRIVATE KEY-----", lesson["lesson"]):
        raise ServiceError(400, "候选经验疑似包含凭证，不允许保存为长期记忆。")
    return {"key": key, "conditions": conditions, "ttlDays": ttl}


def same_scope(memory, lesson, conversation_id):
    return (memory["scope"] == lesson["scope"] and memory["type"] == lesson["type"]
            and (lesson["scope"] == "global"
                 or lesson["scope"] == "matter" and bool(lesson.get("matterId")) and memory.get("matterId") == lesson["matterId"]
                 or lesson["scope"] == "conversation" and memory.get("conversationId") == conversation_id))


def admission(memories, lesson, proposed_policy, conversation_id):
    candidates = [m for m in memories if status(m) == "active"
                  and same_scope(m, lesson, conversation_id)
                  and m.get("conditions") == proposed_policy["conditions"]]
    duplicate = next((m for m in candidates if normalized(m["lesson"]) == normalized(lesson["lesson"])), None)
    conflicts = [m for m in candidates if m.get("key") == proposed_policy["key"]
                 and (duplicate is None or m["id"] != duplicate["id"])]
    return duplicate, conflicts


def record(memory, action, **details):
    memory["revision"] = memory.get("revision", 0) + 1
    memory.setdefault("events", []).append({"at": timestamp(utcnow()), "action": action, **details})
    memory["events"] = memory["events"][-30:]


def initialize(memory, approved_policy):
    memory.update(approved_policy, governanceVersion=1,
                  expiresAt=timestamp(utcnow() + timedelta(days=approved_policy["ttlDays"])))
    memory.setdefault("useCount", 0)
    record(memory, "approved")


def exclusion(memory, conversation_id, ignore_preferences=False, at=None, matter_id=None):
    if not visible(memory, conversation_id, matter_id):
        return "不属于当前案件" if memory["scope"] == "matter" else "不属于当前会话"
    reason = {"disabled": "已停用", "expired": "已过期", "superseded": "已被新记忆替代",
              "unreviewed": "缺少治理信息，待人工复核", "rolled_back": "已撤销"}.get(status(memory, at))
    if not reason and ignore_preferences and memory["type"] == "preference":
        reason = "用户要求本轮忽略偏好"
    return reason


def select(memories, query, conversation_id, ignore_preferences=False, at=None, relevance=None, matter_id=None):
    decisions, eligible = [], []
    query = query.casefold()
    for memory in memories:
        reason = exclusion(memory, conversation_id, ignore_preferences, at, matter_id)
        matches = [word for word in memory.get("conditions", []) if word != "*" and word in query]
        semantic = relevance.get(memory["id"]) if relevance is not None else None
        if not reason and memory.get("conditions") != ["*"]:
            if relevance is not None:
                if semantic is None:
                    reason = "超过语义候选预算，本轮未判断"
                elif not semantic["applicable"]:
                    reason = "语义不适用：" + semantic["reason"]
                else:
                    matches = ["语义判断"]
            elif not matches:
                reason = "不满足适用词条件"
        title = "其他案件记忆" if memory["scope"] == "matter" and not visible(memory, conversation_id, matter_id) else memory["title"]
        decision = {"id": memory["id"], "title": title, "used": False, "reason": reason or "待排序"}
        decisions.append(decision)
        if not reason:
            eligible.append((memory, decision, matches))
    # A conversation-specific rule outranks a global one; contextual beats universal.
    eligible.sort(key=lambda item: ({"global": 0, "matter": 1, "conversation": 2}[item[0]["scope"]],
                  bool(item[2]), len(item[2]), item[0]["createdAt"]), reverse=True)
    chosen, keys = [], set()
    for memory, decision, matches in eligible:
        if memory["key"] in keys:
            decision["reason"] = "同一规则已有更具体或更新的记忆"
        elif len(chosen) >= 6:
            decision["reason"] = "超过本轮最多 6 条的预算"
        else:
            keys.add(memory["key"])
            semantic = relevance.get(memory["id"]) if relevance is not None else None
            decision.update(used=True, reason=("语义适用：" + semantic["reason"] if semantic else
                            "适用词命中：" + "、".join(matches)) if matches else "通用规则")
            chosen.append({**memory, "reason": decision["reason"]})
    return chosen, decisions
