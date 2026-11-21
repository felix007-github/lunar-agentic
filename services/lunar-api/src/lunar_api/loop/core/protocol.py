"""Request validation, model-output contracts and SSE formatting."""
import json
import re

from fastapi import Request
from fastapi.responses import JSONResponse


class ServiceError(Exception):
    def __init__(self, status: int, message: str):
        self.status, self.message = status, message
        super().__init__(message)


async def error_response(_request: Request, error: ServiceError):
    return JSONResponse({"error": error.message}, status_code=error.status)


async def read_body(request: Request) -> dict:
    content = bytearray()
    async for chunk in request.stream():
        content.extend(chunk)
        if len(content) > 450_000:
            raise ServiceError(413, "请求内容过长。")
    try:
        result = json.loads(content or b"{}")
    except (ValueError, UnicodeDecodeError) as error:
        raise ServiceError(400, "请求必须是 JSON。") from error
    if not isinstance(result, dict):
        raise ServiceError(400, "请求必须是 JSON 对象。")
    return result


def event(kind: str, value: dict) -> str:
    return f"event: {kind}\ndata: {json.dumps(value, ensure_ascii=False)}\n\n"


async def iter_events(lines):
    kind, data = "message", []
    async for line in lines:
        if line.startswith("event:"):
            kind = line[6:].strip()
        elif line.startswith("data:"):
            data.append(line[5:].lstrip())
            if sum(map(len, data)) > 2_000_000:
                raise ServiceError(502, "模型流事件过长。")
        elif not line and data:
            yield kind, "\n".join(data)
            kind, data = "message", []
    if data:
        yield kind, "\n".join(data)


def required_text(value, label: str, maximum=12_000) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ServiceError(400, f"{label}不能为空，且不能超过 {maximum} 字符。")
    return value.strip()


def parse_object(text: str) -> dict:
    text = re.sub(r"^```(?:json)?\s*", "", text.strip(), flags=re.I)
    text = re.sub(r"\s*```$", "", text)
    try:
        value = json.loads(text)
    except ValueError as error:
        raise ServiceError(502, "模型没有返回有效 JSON，请重试。") from error
    if not isinstance(value, dict):
        raise ServiceError(502, "模型结构化输出无效。")
    return value


def validate_lesson(value: dict) -> dict:
    for key, limit in (("title", 100), ("lesson", 1800), ("rationale", 1800)):
        item = value.get(key)
        if not isinstance(item, str) or not item.strip() or len(item) > limit:
            raise ServiceError(502, f"反思字段 {key} 无效。")
    if value.get("type") not in ("preference", "strategy", "fact"):
        raise ServiceError(502, "反思类型无效。")
    if value.get("scope") not in ("global", "conversation", "matter"):
        raise ServiceError(502, "记忆作用域无效。")
    if value.get("type") == "fact" and value.get("scope") != "matter":
        raise ServiceError(502, "案件陈述只能保存为案件级记忆。")
    tags = value.get("tags")
    if not isinstance(tags, list) or len(tags) > 8 or any(
        not isinstance(tag, str) or not tag.strip() or len(tag) > 40 for tag in tags
    ):
        raise ServiceError(502, "记忆标签无效。")
    result = {key: value[key].strip() if isinstance(value[key], str) else value[key]
              for key in ("title", "lesson", "rationale", "type", "scope", "tags")}
    if any(key in value for key in ("key", "conditions", "ttlDays")):
        from lunar_api.loop.memory.governance import policy
        result.update(policy(result, value))
    return result


def validate_judgment(value: dict, candidate_is_a: bool) -> dict:
    if (
        any(type(value.get(key)) is not int or not 0 <= value[key] <= 10
            for key in ("scoreA", "scoreB"))
        or not isinstance(value.get("reason"), str)
        or not value["reason"].strip() or len(value["reason"]) > 4000
        or any(type(value.get(key)) is not bool for key in ("constraintsA", "constraintsB"))
    ):
        raise ServiceError(502, "评估模型返回的评分结构无效。")
    before, after = ((value["scoreB"], value["scoreA"]) if candidate_is_a
                     else (value["scoreA"], value["scoreB"]))
    satisfied = value["constraintsA" if candidate_is_a else "constraintsB"]
    return {"before": before, "after": after, "reason": value["reason"],
            "constraintsSatisfied": satisfied,
            "passed": after > before and after >= 7 and satisfied}
