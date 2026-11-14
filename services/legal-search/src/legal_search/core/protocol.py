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
