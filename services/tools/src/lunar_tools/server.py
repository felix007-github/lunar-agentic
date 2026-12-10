"""Typed MCP boundary; search and document access remain domain capabilities."""

import copy
import json
from typing import Annotated, Any, Literal

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

from lunar_tools.capabilities.legal import (
    LEGAL_CONTRACT,
    CatalogError,
    DocumentCatalog,
    implementation_fingerprint,
    literal_query,
)

DEFAULT_PORT = 4322
HTTP_HOST = "127.0.0.1"
HTTP_PATH = "/mcp"
MANIFEST_URI = "legal://catalog/manifest"
LIMITATION = (
    "仅检索显式配置的本地资料，默认目录为空，未连接真实法律数据库。"
    "合成资料不对应真实判例或法律结论。"
)
Query = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
]
Jurisdiction = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)
]
DocumentId = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)
]
Year = Annotated[int, Field(strict=True, ge=0, le=2100)]
Limit = Annotated[int, Field(strict=True, ge=1, le=10)]
Fingerprint = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")]


class SearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    query: Query
    jurisdiction: Jurisdiction | None = None
    year_from: Year = 0
    limit: Limit = 2


class GetInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    document_id: DocumentId


class DocumentMetadata(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    id: str
    title: str
    jurisdiction: str
    year: int
    topic: str
    synthetic: Literal[True]


class LegalDocument(DocumentMetadata):
    text: str


class SearchFilters(BaseModel):
    jurisdiction: str | None
    year_from: int


class SearchResults(BaseModel):
    query: str
    filters: SearchFilters
    documents: list[DocumentMetadata]
    count: int
    catalogFingerprint: Fingerprint
    queryExpression: str
    synthetic: Literal[True] = True
    limitation: str = LIMITATION


class DocumentResult(BaseModel):
    document: LegalDocument
    catalogFingerprint: Fingerprint
    synthetic: Literal[True] = True
    limitation: str = LIMITATION


INPUT_MODELS = {"search_legal_documents": SearchInput, "get_legal_document": GetInput}


class LegalMCPServer(MCPServer):
    async def list_tools(self):
        # Keep discovery and invocation on the same strict, flat input contract.
        tools = await super().list_tools()
        return [
            tool.model_copy(
                update={"input_schema": INPUT_MODELS[tool.name].model_json_schema()}
            )
            if tool.name in INPUT_MODELS
            else tool
            for tool in tools
        ]

    async def call_tool(self, name: str, arguments: dict[str, Any], context=None):
        if name in INPUT_MODELS:
            try:
                arguments = INPUT_MODELS[name].model_validate(arguments).model_dump()
            except ValidationError as error:
                issues = "; ".join(
                    ".".join(map(str, item["loc"]))[:160] + ": " + item["msg"]
                    for item in error.errors(
                        include_input=False, include_context=False, include_url=False
                    )[:4]
                )
                raise ToolError("工具参数无效：" + issues) from None
        return await super().call_tool(name, arguments, context)


def create_server(catalog: DocumentCatalog | None = None) -> MCPServer:
    """Own a corpus snapshot so callers cannot mutate a running server's data."""
    catalog = copy.copy(catalog) if catalog is not None else DocumentCatalog()
    rows = copy.deepcopy(catalog.rows)
    catalog.rows = rows
    fingerprint = implementation_fingerprint(rows)
    fields = tuple(DocumentMetadata.model_fields)
    metadata = [
        DocumentMetadata.model_validate({key: row[key] for key in fields}).model_dump()
        for row in rows
    ]

    def require_identity():
        if implementation_fingerprint(catalog.rows) != fingerprint:
            raise ToolError("资料库或能力实现在当前进程中发生变化，请重启工具服务。")

    server = LegalMCPServer(
        "lunar-tools",
        version="0.1.0",
        instructions=LIMITATION
        + "先使用 search_legal_documents 查找资料，再按返回编号读取原文。",
        log_level="WARNING",
    )

    @server.resource(
        MANIFEST_URI,
        name="legal_catalog_manifest",
        title="法律资料库身份与目录",
        description="只读资料目录与能力指纹；不含原文，供调用方验证同一资料版本。",
        mime_type="application/json",
    )
    def legal_catalog_manifest() -> str:
        require_identity()
        return json.dumps(
            {
                "contract": LEGAL_CONTRACT,
                "fingerprint": fingerprint,
                "documents": metadata,
            },
            ensure_ascii=False,
        )

    annotations = ToolAnnotations(
        read_only_hint=True,
        destructive_hint=False,
        idempotent_hint=True,
        open_world_hint=False,
    )

    @server.tool(
        name="search_legal_documents",
        title="搜索合成法律资料",
        description="按关键词检索本地合成资料，可同时限定地区和起始年份。返回资料编号和元信息；读取全文请调用 get_legal_document。",
        annotations=annotations,
    )
    def search_legal_documents(
        query: Query,
        jurisdiction: Jurisdiction | None = None,
        year_from: Year = 0,
        limit: Limit = 2,
    ) -> SearchResults:
        try:
            require_identity()
            expression = literal_query(query)
            documents = catalog.search(
                query, jurisdiction=jurisdiction, year_from=year_from, limit=limit
            )
        except CatalogError as error:
            raise ToolError(str(error)) from None
        require_identity()
        return SearchResults(
            query=query,
            filters=SearchFilters(jurisdiction=jurisdiction, year_from=year_from),
            documents=[
                DocumentMetadata.model_validate({key: row[key] for key in fields})
                for row in documents
            ],
            count=len(documents),
            catalogFingerprint=fingerprint,
            queryExpression=expression,
        )

    @server.tool(
        name="get_legal_document",
        title="读取合成法律资料原文",
        description="按搜索结果中的资料编号读取原文和出处元信息，仅能访问本地合成资料库。",
        annotations=annotations,
    )
    def get_legal_document(document_id: DocumentId) -> DocumentResult:
        try:
            require_identity()
            document = catalog.get(document_id)
        except CatalogError as error:
            raise ToolError(str(error)) from None
        require_identity()
        return DocumentResult(
            document=LegalDocument.model_validate(document),
            catalogFingerprint=fingerprint,
        )

    return server


def _http_options(port: int) -> dict[str, Any]:
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError("port must be an integer from 1 to 65535")
    return {
        "host": HTTP_HOST,
        "streamable_http_path": HTTP_PATH,
        "stateless_http": True,
        "json_response": True,
        "transport_security": TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[f"{HTTP_HOST}:{port}", f"localhost:{port}"],
            allowed_origins=[],
        ),
    }


def create_http_app(
    port: int = DEFAULT_PORT, *, catalog: DocumentCatalog | None = None
):
    """Build the loopback ASGI endpoint; the caller owns its server and lifespan."""
    options = _http_options(port)
    return create_server(catalog=catalog).streamable_http_app(**options)
