"""Automatic, evidence-backed memory consolidation after normal conversations."""
import copy
from datetime import datetime
from uuid import uuid4

from lunar_api.loop.memory.governance import initialize, normalized, policy, record, same_scope, status
from lunar_api.loop.core.protocol import ServiceError, validate_lesson
from lunar_api.loop.storage.store import now
from lunar_api.loop.memory.rollback import before_replacement, capture_rollback
from lunar_api.loop.memory.matters import bind_scope

AUTOMATIC_TTL_DAYS = 30


def newer_than_disable(memory, user, assistant):
    """A fresh explicit request may replace a disabled rule; old jobs may not."""
    if user["id"] == memory.get("evidence", {}).get("messageId"):
        return False
    disabled_version = memory.get("disabledAtVersion")
    request_version = assistant.get("trace", {}).get("version")
    if isinstance(disabled_version, int):
        return isinstance(request_version, int) and request_version >= disabled_version
    # Older records have control timestamps but no disabledAtVersion.
    disabled_at = next((e["at"] for e in reversed(memory.get("events", []))
                        if e.get("action") == "disabled"), None)
    try:
        return datetime.fromisoformat(user["createdAt"].replace("Z", "+00:00")) >= datetime.fromisoformat(disabled_at.replace("Z", "+00:00"))
    except (KeyError, TypeError, ValueError, AttributeError):
        return False


def consolidate(state, chat, user, assistant, observation):
    if observation.get("skip") is True:
        return {"status": "skipped", "reason": str(observation.get("reason", "没有长期记忆信号"))[:300]}
    # Lifecycle defaults are server policy, not a value the model may choose.
    automatic = {**observation, "ttlDays": AUTOMATIC_TTL_DAYS}
    lesson = bind_scope(validate_lesson(automatic), chat)
    if not all(key in observation for key in ("key", "conditions")):
        raise ServiceError(502, "自动记忆缺少适用规则。")
    approved = policy(lesson, automatic)
    quote = observation.get("evidenceQuote")
    kind = observation.get("evidenceKind")
    confidence = observation.get("confidence")
    if (not isinstance(quote, str) or not quote.strip() or quote not in user["content"]
        or kind not in ("explicit", "inferred") or type(confidence) not in (int, float)
        or not 0 <= confidence <= 1):
        raise ServiceError(502, "自动记忆证据或置信度无效。")
    if lesson["type"] == "fact":
        if kind != "explicit" or confidence < .85:
            return {"status": "skipped", "reason": "案件陈述只记录明确提供的内容，不将推断保存为事实。"}
        if not approved["key"].startswith("fact."):
            raise ServiceError(502, "案件陈述需使用 fact. 开头的独立规则键。")
        if len(user["content"]) > 1800:
            return {"status": "skipped", "reason": "案件陈述过长，本版未自动保存；当前聊天仍可使用。"}
        # Preserve attribution, negations and uncertainty instead of model paraphrases.
        lesson["lesson"] = user["content"]
        quote = user["content"]
        approved["conditions"] = ["*"]
        lesson.update(conditions=["*"], assertionStatus="user_reported")
        approved = policy(lesson, approved)
    evidence = {"conversationId": chat["id"], "messageId": user["id"], "answerId": assistant["id"],
                "source": "user_message", "feedback": user["content"], "quote": quote,
                "kind": kind, "quoteVerified": True}
    if lesson["scope"] == "matter":
        evidence["matterId"] = lesson["matterId"]
    if lesson["type"] == "fact":
        evidence["assertionStatus"] = "user_reported"
    related = [m for m in state["memories"] if same_scope(m, lesson, chat["id"])
               and m.get("key") == approved["key"]]
    duplicate = next((m for m in related if normalized(m["lesson"]) == normalized(lesson["lesson"])
                      and m.get("conditions") == approved["conditions"]), None)
    previous = [p for p in state["proposals"] if p.get("automatic")
                and p.get("outcome") == "observing" and p["lesson"].get("key") == approved["key"]
                and same_scope({**p["lesson"], "conversationId": p["conversationId"]}, lesson, chat["id"])
                and p["lesson"].get("conditions") == approved["conditions"]
                and normalized(p["lesson"]["lesson"]) == normalized(lesson["lesson"])
                and p.get("confidence", 0) >= .85]
    support = {p["evidence"]["messageId"] for p in previous}
    support.add(user["id"])
    explicit = kind == "explicit" and confidence >= .85
    ready = confidence >= .85 and (explicit or len(support) >= 3)
    active = [m for m in related if status(m) == "active"]
    disabled = [m for m in related if status(m) in ("disabled", "rolled_back")]
    fresh_explicit = explicit and all(newer_than_disable(m, user, assistant) for m in disabled)
    proposal = {"id": str(uuid4()), "automatic": True, "conversationId": chat["id"],
                "messageId": assistant["id"], "feedback": user["content"], "lesson": lesson,
                "evidence": evidence, "confidence": confidence, "supportCount": len(support),
                "activated": False, "createdAt": now(), "judgment": {"passed": False},
                "outcome": "observing", "reason": "推断经验继续观察；需至少三条独立消息支持，不覆盖已生效的不同规则。"}
    if disabled and not fresh_explicit:
        proposal.update(outcome="blocked", reason="同一规则已停用；推断或旧消息不能恢复，新的明确用户要求可以重新设置。")
    elif duplicate and status(duplicate) == "active":
        if explicit and duplicate.get("evidence", {}).get("kind") != "explicit":
            duplicate["evidence"] = copy.deepcopy(evidence)
        record(duplicate, "auto_reinforced", messageId=user["id"])
        proposal.update(outcome="reinforced", reason="再次获得支持，复用现有记忆。", memoryId=duplicate["id"])
        state["version"] += 1
    elif ready and (explicit or not active):
        if len(state["memories"]) >= 100:
            proposal.update(outcome="blocked", reason="记忆容量已满，本次未写入。")
        else:
            memory = {**lesson, "id": str(uuid4()), "conversationId": chat["id"], "createdAt": now(),
                      "active": True, "sourceProposalId": proposal["id"], "evidence": copy.deepcopy(evidence),
                      "automatic": True, "supportCount": len(support)}
            initialize(memory, approved)
            record(memory, "auto_created", basis=kind, messageId=user["id"])
            replaced = active + (disabled if fresh_explicit else [])
            before = before_replacement(replaced)
            for old in replaced:
                old.update(active=False, replacedBy=memory["id"])
                record(old, "auto_superseded", replacementId=memory["id"])
            state["memories"].append(memory)
            proposal.update(activated=True, memoryId=memory["id"], outcome="replaced" if replaced else "created",
                            reason="停用后收到新的明确要求，按最新意愿创建记忆，保留旧停用记录。" if disabled else
                                   "新的明确表达替代同键旧规则。" if active else "证据达到自动记忆门槛。")
            capture_rollback(proposal, memory, before, replaced)
            state["version"] += 1
    state["proposals"].insert(0, proposal)
    del state["proposals"][100:]
    return {"status": "done", "outcome": proposal["outcome"], "reason": proposal["reason"],
            "proposalId": proposal["id"]}
