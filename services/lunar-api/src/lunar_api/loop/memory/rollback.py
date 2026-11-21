"""Auditable undo of the latest memory mutation; never rewind later user choices."""
from lunar_api.loop.core.protocol import ServiceError
from lunar_api.loop.memory.governance import record, same_scope, status, timestamp, utcnow


def before_replacement(memories):
    return [{"id": m["id"], "active": m["active"], "replacedBy": m.get("replacedBy")} for m in memories]


def capture_rollback(proposal, target, before, memories):
    lookup = {m["id"]: m for m in memories}
    proposal["rollbackSnapshot"] = {"targetRevision": target.get("revision", 0),
            "previous": [{**item, "revisionAfter": lookup[item["id"]].get("revision", 0)} for item in before]}


def legacy_snapshot(target, proposal, memories):
    """Support old records only when their final events prove no later mutations."""
    events = target.get("events", [])
    if not events or events[-1].get("action") not in ("auto_created", "approved"):
        raise ServiceError(409, "此历史记忆缺少安全撤销快照，或后来又被修改；可以停用当前记忆。")
    previous = []
    for memory in memories:
        if memory.get("replacedBy") != target["id"]:
            continue
        history = memory.get("events", [])
        if not history or history[-1].get("action") not in ("auto_superseded", "superseded") or history[-1].get("replacementId") != target["id"]:
            raise ServiceError(409, "上一版本后来有其他操作，不能按旧记录恢复。")
        last_control = next((e.get("action") for e in reversed(history[:-1]) if e.get("action") in
                             ("approved", "auto_created", "enabled", "disabled", "rollback_restored", "rolled_back")), None)
        if last_control is None:
            raise ServiceError(409, "历史记录无法确认上一版本原来的启用状态。")
        previous.append({"id": memory["id"], "active": last_control not in ("disabled", "rolled_back"),
                         "replacedBy": None, "revisionAfter": memory.get("revision", 0)})
    # A replaced record without a surviving predecessor may be undone, but not rebuilt.
    return {"targetRevision": target.get("revision", 0), "previous": previous,
            "missingPrevious": not previous and proposal.get("outcome") == "replaced"}


def plan_rollback(state, proposal):
    if proposal.get("rolledBackAt"):
        raise ServiceError(409, "这次更新已经撤销。")
    if proposal.get("evaluation"):
        raise ServiceError(409, "评测导入记录是历史展示副本，请在正常对话的更新记录中撤销。")
    if not proposal.get("activated") or not proposal.get("memoryId"):
        raise ServiceError(409, "这条记录没有创建可撤销的生效记忆。")
    memories = state["memories"]
    target = next((m for m in memories if m["id"] == proposal["memoryId"]), None)
    if target is None:
        raise ServiceError(409, "这次更新对应的记忆已删除。")
    if target.get("sourceProposalId") != proposal["id"]:
        raise ServiceError(409, "重复印证没有创建独立记忆，不能撤销原有记忆。")
    if status(target) != "active":
        raise ServiceError(409, "这条记忆已停用、过期、撤销或被后续更新替代，不能覆盖后续选择。")
    snapshot = proposal.get("rollbackSnapshot") or legacy_snapshot(target, proposal, memories)
    if target.get("revision", 0) != snapshot["targetRevision"]:
        raise ServiceError(409, "这条记忆后来又被修改或确认过，请操作最新记录。")
    restored, skipped = [], []
    if snapshot.get("missingPrevious"):
        skipped.append({"id": None, "reason": "上一版本已删除，不能凭空重建。"})
    for item in snapshot["previous"]:
        old = next((m for m in memories if m["id"] == item["id"]), None)
        if not item["active"]:
            skipped.append({"id": item["id"], "reason": "上一版本在更新前已停用或撤销，不自动启用。"})
        elif old is None:
            skipped.append({"id": item["id"], "reason": "上一版本已删除，不重建。"})
        elif old.get("revision", 0) != item["revisionAfter"] or old.get("replacedBy") != target["id"]:
            raise ServiceError(409, "上一版本后来已被修改，不能覆盖后续操作。")
        elif not same_scope(old, target, target.get("conversationId")) or old.get("key") != target.get("key"):
            raise ServiceError(409, "记忆作用域或规则键发生变化，不能跨范围恢复。")
        elif status({**old, "active": True, "replacedBy": item.get("replacedBy")}) != "active":
            skipped.append({"id": item["id"], "reason": "上一版本已过期或缺少治理信息，不自动续期。"})
        else:
            restored.append(old)
    others = [m for m in memories if m["id"] != target["id"] and status(m) == "active"
              and m.get("key") == target.get("key") and same_scope(m, target, target.get("conversationId"))]
    if others and restored:
        raise ServiceError(409, "同一规则存在其他生效记忆，恢复旧版本会冲突，请先处理最新选择。")
    return {"target": target, "restored": restored, "skipped": skipped}


def rollback_info(state, proposal):
    try:
        plan = plan_rollback(state, proposal)
        return {"allowed": True, "targetId": plan["target"]["id"],
                "restored": [{"id": m["id"], "title": m["title"], "lesson": m["lesson"]} for m in plan["restored"]],
                "skipped": plan["skipped"]}
    except ServiceError as error:
        return {"allowed": False, "reason": error.message}


def apply_rollback(state, proposal, plan):
    target = plan["target"]
    at = timestamp(utcnow())
    restored_ids = [m["id"] for m in plan["restored"]]
    target.update(active=False, rolledBackAt=at, disabledAtVersion=state["version"] + 1)
    record(target, "rolled_back", proposalId=proposal["id"], restoredIds=restored_ids)
    for old in plan["restored"]:
        old.pop("replacedBy", None)
        old["active"] = True
        record(old, "rollback_restored", proposalId=proposal["id"], rejectedMemoryId=target["id"])
    proposal.update(rolledBackAt=at, rollback={"targetId": target["id"], "restoredIds": restored_ids,
                                             "skipped": plan["skipped"], "version": state["version"] + 1})
    state["version"] += 1
