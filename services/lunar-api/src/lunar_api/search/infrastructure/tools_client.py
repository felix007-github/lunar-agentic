"""MCP client boundary: one execution pins one remote catalog identity."""

import asyncio
import copy
import json
import math
import os
import re
from contextlib import AsyncExitStack, asynccontextmanager
from urllib.parse import urlsplit

import httpx2
from mcp import Client
from mcp.shared.exceptions import MCPError

from lunar_api.common.errors import ServiceError

MANIFEST_URI = "legal://catalog/manifest"
METADATA_KEYS = {"id", "title", "jurisdiction", "year", "topic", "synthetic"}


class ToolsUnavailable(ServiceError):
    """A transport failure may resume from an already committed checkpoint."""

    def __init__(self):
        super().__init__(503, "资料工具服务暂时无法连接，请启动工具服务后重试或继续执行。")


def _protocol_error():
    return ServiceError(502, "资料工具服务返回的数据不符合约定。")


def _leaves(error):
    if isinstance(error, BaseExceptionGroup):
        return [leaf for item in error.exceptions for leaf in _leaves(item)]
    return [error]


def _translate(error):
    if isinstance(error, ServiceError):
        return error
    if isinstance(error, BaseExceptionGroup):
        errors = [_translate(item) for item in _leaves(error) if not isinstance(item, asyncio.CancelledError)]
        if not errors:
            return _protocol_error()
        return next((item for item in errors if not isinstance(item, ToolsUnavailable)), errors[0])
    if isinstance(error, MCPError):
        # SDK request timeouts, closed connections and server-internal failures
        # are transport-level outages; other codes are protocol violations.
        return (
            ToolsUnavailable()
            if error.code in (-32000, -32001, -32603)
            else _protocol_error()
        )
    if isinstance(error, httpx2.HTTPStatusError):
        return (
            ToolsUnavailable()
            if error.response.status_code in (502, 503, 504)
            else _protocol_error()
        )
    if isinstance(error, (TimeoutError, OSError, httpx2.RequestError)) or type(error).__name__ in (
        "EndOfStream", "ClosedResourceError", "BrokenResourceError", "StreamableHTTPError",
    ):
        return ToolsUnavailable()
    return _protocol_error()


def _metadata(value):
    if (not isinstance(value, dict) or set(value) != METADATA_KEYS
            or any(not isinstance(value.get(key), str) or not value[key] for key in ("id", "title", "jurisdiction", "topic"))
            or type(value.get("year")) is not int or not 0 <= value["year"] <= 2100
            or value.get("synthetic") is not True):
        raise _protocol_error()
    return copy.deepcopy(value)


def _manifest(value):
    if (not isinstance(value, dict) or set(value) != {"contract", "fingerprint", "documents"}
            or value.get("contract") != "legal-tools/v2"
            or not isinstance(value.get("fingerprint"), str)
            or re.fullmatch(r"[0-9a-f]{64}", value["fingerprint"]) is None
            or not isinstance(value.get("documents"), list)):
        raise _protocol_error()
    docs = [_metadata(item) for item in value["documents"]]
    if len({item["id"] for item in docs}) != len(docs):
        raise _protocol_error()
    return {**value, "documents": docs}


class PinnedToolsSession:
    def __init__(self, client, timeout):
        self.client, self.timeout = client, timeout
        self.manifest = None

    @property
    def fingerprint(self):
        return self.manifest["fingerprint"]

    async def _request(self, operation):
        try:
            async with asyncio.timeout(self.timeout):
                return await operation()
        except Exception as error:
            raise _translate(error) from error

    async def read_manifest(self):
        result = await self._request(lambda: self.client.read_resource(MANIFEST_URI, cache_mode="bypass"))
        try:
            if len(result.contents) != 1 or not isinstance(result.contents[0].text, str):
                raise _protocol_error()
            return _manifest(json.loads(result.contents[0].text))
        except (AttributeError, TypeError, ValueError) as error:
            raise _protocol_error() from error

    async def verify(self):
        current = await self.read_manifest()
        if current != self.manifest:
            raise ServiceError(409, "资料工具版本在执行中变化，请重新提问。")

    async def _tool(self, name, arguments):
        result = await self._request(lambda: self.client.call_tool(name, arguments, read_timeout_seconds=self.timeout))
        if result.is_error:
            # A restarted capability may reject an ID from the pinned catalog.
            # Distinguish that identity change without retrying the tool call.
            try:
                await self.verify()
            except ServiceError as error:
                if error.status == 409:
                    raise
            raise ServiceError(502, "资料工具执行失败，请检查工具服务。")
        value = result.structured_content
        if not isinstance(value, dict):
            raise _protocol_error()
        if (not isinstance(value.get("catalogFingerprint"), str)
                or re.fullmatch(r"[0-9a-f]{64}", value["catalogFingerprint"]) is None):
            raise _protocol_error()
        if value.get("catalogFingerprint") != self.fingerprint:
            raise ServiceError(409, "资料工具版本在执行中变化，请重新提问。")
        return value

    def _document(self, value, *, full=False):
        if not isinstance(value, dict) or set(value) != METADATA_KEYS | ({"text"} if full else set()):
            raise _protocol_error()
        metadata = _metadata({key: value[key] for key in METADATA_KEYS})
        expected = next((item for item in self.manifest["documents"] if item["id"] == value["id"]), None)
        if expected != metadata or (full and (not isinstance(value["text"], str) or not value["text"])):
            raise _protocol_error()
        return copy.deepcopy(value)

    async def search(self, query, *, jurisdiction=None, year_from=0, limit=2):
        value = await self._tool("search_legal_documents", {
            "query": query, "jurisdiction": jurisdiction, "year_from": year_from, "limit": limit,
        })
        if (set(value) != {"query", "filters", "documents", "count", "catalogFingerprint", "queryExpression", "synthetic", "limitation"}
                or value.get("synthetic") is not True or not isinstance(value.get("limitation"), str)
                or not isinstance(value.get("filters"), dict) or type(value['filters'].get('year_from')) is not int
                or value.get("query") != query or value.get("filters") != {"jurisdiction": jurisdiction, "year_from": year_from}
                or not isinstance(value.get("queryExpression"), str) or not value["queryExpression"]
                or not isinstance(value.get("documents"), list) or type(value.get("count")) is not int
                or value["count"] != len(value["documents"]) or value["count"] > limit):
            raise _protocol_error()
        docs = [self._document(item) for item in value["documents"]]
        if len({item["id"] for item in docs}) != len(docs):
            raise _protocol_error()
        return {**value, "documents": docs}

    async def get(self, document_id):
        value = await self._tool("get_legal_document", {"document_id": document_id})
        if (set(value) != {"document", "catalogFingerprint", "synthetic", "limitation"}
                or value.get("synthetic") is not True or not isinstance(value.get("limitation"), str)):
            raise _protocol_error()
        doc = self._document(value.get("document"), full=True)
        if doc["id"] != document_id:
            raise _protocol_error()
        return doc


class ToolsClient:
    def __init__(self, client_factory=None, url=None, timeout=None):
        self.url = url or os.getenv("TOOLS_MCP_URL", "http://127.0.0.1:4322/mcp")
        self.timeout = float(timeout if timeout is not None else os.getenv("TOOLS_MCP_TIMEOUT_SECONDS", "10"))
        parsed = urlsplit(self.url)
        if (parsed.scheme not in ("http", "https") or not parsed.netloc or parsed.username or parsed.password
                or parsed.query or parsed.fragment or not math.isfinite(self.timeout) or self.timeout <= 0):
            raise ValueError("Invalid MCP tools endpoint or timeout")
        self.client_factory = client_factory or (lambda: Client(
            self.url, mode="legacy", cache=None, read_timeout_seconds=self.timeout, input_required_max_rounds=0,
        ))

    @asynccontextmanager
    async def session(self, expected_fingerprint=None):
        # Enter and exit SDK task groups in the calling task. A timeout only
        # bounds individual I/O operations, never the subsequent model call.
        failure = None
        owner = asyncio.current_task()
        cancel_requests = owner.cancelling()
        try:
            async with AsyncExitStack() as stack:
                async with asyncio.timeout(self.timeout):
                    client = await stack.enter_async_context(self.client_factory())
                session = PinnedToolsSession(client, self.timeout)
                session.manifest = await session.read_manifest()
                if expected_fingerprint is not None and session.fingerprint != expected_fingerprint:
                    raise ServiceError(409, "资料工具版本已变化，请重新提问。")
                try:
                    yield session
                except BaseException as error:
                    failure = error
                    raise
        except BaseException as error:
            # Connection/manifest setup has not yielded to the application yet.
            # SDK cleanup may replace caller cancellation with a stream error
            # (or an exception group); it must still cancel the owning run.
            if owner.cancelling() > cancel_requests:
                if isinstance(failure, asyncio.CancelledError):
                    raise failure
                if isinstance(error, asyncio.CancelledError):
                    raise
                raise asyncio.CancelledError() from error
            # SDK task groups may wrap an exception thrown by the application.
            # Preserve it, particularly model timeouts and cancellation.
            if failure is not None:
                # A failed SDK background task also cancels its owner before
                # TaskGroup.__aexit__ reveals the underlying transport error.
                # AnyIO removes that internal cancel request on exit; an actual
                # caller task.cancel() remains counted and takes precedence.
                if (isinstance(failure, asyncio.CancelledError) and isinstance(error, BaseExceptionGroup)
                        and owner.cancelling() <= cancel_requests):
                    causes = [item for item in _leaves(error) if not isinstance(item, asyncio.CancelledError)]
                    if causes and all(isinstance(item, Exception) for item in causes):
                        raise _translate(error) from error
                raise failure
            if not isinstance(error, Exception):
                raise
            raise _translate(error) from error

    async def manifest(self):
        async with self.session() as session:
            return copy.deepcopy(session.manifest)
