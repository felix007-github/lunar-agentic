from urllib.parse import quote

import httpx

from ..core.errors import ServiceError
from ..schemas.contracts import validate


class CoreChatStore:
    def __init__(self, base_url: str, client: httpx.AsyncClient):
        self.base_url = base_url.rstrip("/")
        self.client = client

    def endpoint(self, document_id: str) -> str:
        return f"{self.base_url}/review-cases/{quote(document_id, safe='')}/chat-messages"

    async def send(self, method, url, *, body=None, optional=False):
        try:
            response = await self.client.request(method, url, json=body, timeout=15)
            if response.status_code == 404 and optional:
                return None
            if response.is_error:
                raise ServiceError(
                    404 if response.status_code == 404 else 503,
                    "chat-storage-unavailable",
                    "文档不存在。"
                    if response.status_code == 404
                    else "聊天记录存储服务暂不可用，请稍后重试。",
                )
            return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise ServiceError(
                503, "chat-storage-unavailable", "聊天记录存储服务暂不可用，请稍后重试。"
            ) from exc

    def message(self, value, document_id):
        result = validate("chat_message", value, status=502, code="invalid-chat-history")
        if result["review_case_id"] != document_id:
            raise ServiceError(502, "invalid-chat-history", "聊天记录返回的文档归属无效。")
        return result

    async def list(self, document_id, before=None):
        url = self.endpoint(document_id) + (f"?before={before}" if before is not None else "")
        page = validate(
            "chat_page", await self.send("GET", url), status=502, code="invalid-chat-history"
        )
        return {**page, "items": [self.message(item, document_id) for item in page["items"]]}

    async def get(self, document_id, message_id):
        value = await self.send(
            "GET", self.endpoint(document_id) + "/" + quote(message_id, safe=""), optional=True
        )
        return None if value is None else self.message(value, document_id)

    async def save(self, document_id, message_id, message):
        body = {key: message[key] for key in ("role", "content", "status", "metadata_json")}
        value = await self.send(
            "PUT", self.endpoint(document_id) + "/" + quote(message_id, safe=""), body=body
        )
        return self.message(value, document_id)
