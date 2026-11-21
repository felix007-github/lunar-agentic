"""Two synthetic matters for the local MVP, not a production access-control model."""
from lunar_api.loop.core.protocol import ServiceError

MATTERS = ({"id": "demo-a", "name": "案件 A"}, {"id": "demo-b", "name": "案件 B"})


def validate_matter(value):
    if value is None:
        return None
    if not isinstance(value, str) or value not in {m["id"] for m in MATTERS}:
        raise ServiceError(400, "请选择案件 A、案件 B 或通用对话。")
    return value


def visible(memory, conversation_id, matter_id=None):
    return (memory["scope"] == "global"
            or memory["scope"] == "conversation" and memory.get("conversationId") == conversation_id
            or memory["scope"] == "matter" and bool(matter_id) and memory.get("matterId") == matter_id)


def bind_scope(lesson, chat):
    if lesson["scope"] == "matter":
        lesson["matterId"] = validate_matter(chat.get("matterId"))
        if not lesson["matterId"]:
            raise ServiceError(400, "案件记忆必须绑定当前会话的案件，不能保存到通用对话。")
    return lesson
