"""MCP JSON-RPC contracts over the real in-memory transport, without a model."""

import importlib.util
import json
import sys
import unittest
from contextlib import asynccontextmanager
from unittest.mock import patch

from lunar_tools.capabilities.legal import (
    CatalogValidationError,
    DocumentCatalog,
    implementation_fingerprint,
)
from lunar_tools.server import create_server
from mcp import Client
from mcp.types import TextContent

try:
    from .fixtures import sample_documents
except ImportError:
    from fixtures import sample_documents


@asynccontextmanager
async def connected(catalog=None):
    # The default in-process mode uses DirectDispatcher. Legacy mode exercises
    # the real memory-stream JSON-RPC transport and initialize handshake.
    async with Client(create_server(catalog=catalog), mode="legacy") as client:
        yield client


def text_content(result):
    return "\n".join(
        block.text for block in result.content if isinstance(block, TextContent)
    )


class MCPTests(unittest.IsolatedAsyncioTestCase):
    async def manifest(self, client):
        resources = (await client.list_resources()).resources
        self.assertEqual(
            [str(resource.uri) for resource in resources], ["legal://catalog/manifest"]
        )
        result = await client.read_resource("legal://catalog/manifest")
        self.assertEqual(result.contents[0].mime_type, "application/json")
        return json.loads(result.contents[0].text)

    async def test_default_server_exposes_an_empty_catalog_without_demo_document_access(
        self,
    ):
        async with connected() as client:
            manifest = await self.manifest(client)
            self.assertEqual(manifest["documents"], [])
            self.assertEqual(manifest["fingerprint"], implementation_fingerprint([]))
            search = self.structured(
                await client.call_tool("search_legal_documents", {"query": "合同 交付"})
            )
            self.assertEqual(search["count"], 0)
            self.assertEqual(search["documents"], [])
            self.assertEqual(search["catalogFingerprint"], manifest["fingerprint"])
            missing = await client.call_tool(
                "get_legal_document", {"document_id": "DEMO-DELIVERY-1"}
            )
            self.assertTrue(missing.is_error)
            self.assertIn("不存在", text_content(missing))

    async def test_manifest_and_tool_outputs_share_a_frozen_catalog_identity(self):
        catalog = DocumentCatalog(sample_documents())
        async with connected(catalog) as client:
            manifest = await self.manifest(client)
            self.assertEqual(manifest["contract"], "legal-tools/v2")
            self.assertRegex(manifest["fingerprint"], r"^[0-9a-f]{64}$")
            self.assertEqual(len(manifest["documents"]), 10)
            self.assertTrue(
                all("text" not in document for document in manifest["documents"])
            )
            search = self.structured(
                await client.call_tool("search_legal_documents", {"query": "合同 交付"})
            )
            self.assertEqual(search["queryExpression"], '"合同" AND "交付"')
            self.assertEqual(search["catalogFingerprint"], manifest["fingerprint"])
            identifier = search["documents"][0]["id"]
            opened = self.structured(
                await client.call_tool(
                    "get_legal_document", {"document_id": identifier}
                )
            )
            self.assertEqual(opened["catalogFingerprint"], manifest["fingerprint"])
            original_text = opened["document"]["text"]
            catalog.rows[0]["text"] += " external mutation"
            self.assertEqual(await self.manifest(client), manifest)
            unchanged = self.structured(
                await client.call_tool(
                    "get_legal_document", {"document_id": identifier}
                )
            )
            self.assertEqual(unchanged["document"]["text"], original_text)
        async with connected(catalog) as restarted:
            self.assertNotEqual(
                (await self.manifest(restarted))["fingerprint"], manifest["fingerprint"]
            )

    def structured(self, result):
        self.assertFalse(result.is_error, text_content(result))
        self.assertIsInstance(result.structured_content, dict)
        return result.structured_content

    def assert_synthetic(self, result):
        self.assertIs(result["synthetic"], True)
        self.assertIn("合成", result["limitation"])
        self.assertIn("未连接", result["limitation"])
        self.assertIn("真实", result["limitation"])

    async def test_discovery_advertises_only_two_readonly_tools_and_strict_schemas(
        self,
    ):
        async with connected(DocumentCatalog(sample_documents())) as client:
            self.assertIsNotNone(client.server_info)
            self.assertTrue(client.protocol_version)
            definitions = {
                tool.name: tool for tool in (await client.list_tools()).tools
            }
        self.assertEqual(
            set(definitions), {"search_legal_documents", "get_legal_document"}
        )
        for tool in definitions.values():
            with self.subTest(tool=tool.name):
                self.assertEqual(tool.input_schema["type"], "object")
                self.assertIs(tool.input_schema["additionalProperties"], False)
                self.assertEqual(tool.output_schema["type"], "object")
                self.assertIs(tool.annotations.read_only_hint, True)
                self.assertIs(tool.annotations.destructive_hint, False)
                self.assertIs(tool.annotations.idempotent_hint, True)
                self.assertIs(tool.annotations.open_world_hint, False)
        search = definitions["search_legal_documents"].input_schema
        self.assertEqual(
            set(search["properties"]), {"query", "jurisdiction", "year_from", "limit"}
        )
        self.assertIn("query", search["required"])
        self.assertEqual(search["properties"]["query"]["maxLength"], 500)
        self.assertEqual(search["properties"]["year_from"]["minimum"], 0)
        self.assertEqual(search["properties"]["year_from"]["maximum"], 2100)
        self.assertEqual(search["properties"]["limit"]["minimum"], 1)
        self.assertEqual(search["properties"]["limit"]["maximum"], 10)
        document = definitions["get_legal_document"].input_schema
        self.assertEqual(set(document["properties"]), {"document_id"})
        self.assertEqual(document["required"], ["document_id"])
        self.assertEqual(document["properties"]["document_id"]["maxLength"], 160)

    async def test_search_normalizes_filters_and_get_returns_the_same_document_with_text(
        self,
    ):
        async with connected(DocumentCatalog(sample_documents())) as client:
            search = self.structured(
                await client.call_tool(
                    "search_legal_documents",
                    {
                        "query": "  合同 交付  ",
                        "jurisdiction": "  纽约州  ",
                        "year_from": 2024,
                        "limit": 10,
                    },
                )
            )
            self.assert_synthetic(search)
            self.assertEqual(search["query"], "合同 交付")
            self.assertEqual(
                search["filters"], {"jurisdiction": "纽约州", "year_from": 2024}
            )
            self.assertEqual(search["count"], 1)
            self.assertEqual(len(search["documents"]), search["count"])
            metadata = search["documents"][0]
            self.assertEqual(metadata["id"], "DEMO-DELIVERY-3")
            self.assertEqual(
                set(metadata),
                {"id", "title", "jurisdiction", "year", "topic", "synthetic"},
            )
            self.assertIs(metadata["synthetic"], True)
            self.assertGreaterEqual(metadata["year"], 2024)
            opened = self.structured(
                await client.call_tool(
                    "get_legal_document",
                    {
                        "document_id": metadata["id"],
                    },
                )
            )
        self.assert_synthetic(opened)
        for key, value in metadata.items():
            self.assertEqual(opened["document"][key], value)
        self.assertIn("合成", opened["document"]["text"])
        self.assertTrue(opened["document"]["text"])

    async def test_default_search_limit_and_empty_results_are_successful(self):
        async with connected(DocumentCatalog(sample_documents())) as client:
            default = self.structured(
                await client.call_tool(
                    "search_legal_documents",
                    {
                        "query": "合同 交付",
                    },
                )
            )
            self.assertEqual(default["filters"], {"jurisdiction": None, "year_from": 0})
            self.assertEqual(default["count"], 2)
            self.assertEqual(
                [document["id"] for document in default["documents"]],
                [
                    "DEMO-DELIVERY-1",
                    "DEMO-DELIVERY-2",
                ],
            )
            empty = self.structured(
                await client.call_tool(
                    "search_legal_documents",
                    {
                        "query": "合同 付款",
                        "jurisdiction": "马萨诸塞州",
                        "year_from": 2025,
                    },
                )
            )
        self.assert_synthetic(default)
        self.assert_synthetic(empty)
        self.assertEqual(empty["count"], 0)
        self.assertEqual(empty["documents"], [])

    async def test_search_rejects_invalid_arguments_before_accessing_the_catalog(self):
        catalog = DocumentCatalog(sample_documents())
        invalid = [
            {},
            {"query": ""},
            {"query": "   "},
            {"query": "x" * 501},
            {"query": True},
            {"query": 123},
            {"query": ["合同"]},
            {"query": "合同", "unexpected": True},
            *(
                {"query": "合同", "jurisdiction": value}
                for value in ("", " ", "x" * 81, False, 123)
            ),
            *(
                {"query": "合同", "year_from": value}
                for value in (-1, 2101, True, "2024", 2024.5)
            ),
            *({"query": "合同", "limit": value} for value in (0, 11, True, "2", 2.5)),
        ]
        with patch.object(
            catalog,
            "search",
            side_effect=AssertionError(
                "Invalid protocol arguments must not reach the catalog."
            ),
        ) as search:
            async with connected(catalog) as client:
                for arguments in invalid:
                    with self.subTest(arguments=arguments):
                        result = await client.call_tool(
                            "search_legal_documents", arguments
                        )
                        self.assertTrue(result.is_error)
                        self.assertTrue(text_content(result))
                        self.assertIsNone(result.structured_content)
            search.assert_not_called()

    async def test_get_rejects_invalid_arguments_before_accessing_the_catalog(self):
        catalog = DocumentCatalog(sample_documents())
        invalid = [
            {},
            {"document_id": ""},
            {"document_id": "   "},
            {"document_id": "x" * 161},
            {"document_id": 1},
            {"document_id": None},
            {"document_id": "DEMO-DELIVERY-3", "unexpected": True},
        ]
        with patch.object(
            catalog,
            "get",
            side_effect=AssertionError(
                "Invalid protocol arguments must not reach the catalog."
            ),
        ) as get:
            async with connected(catalog) as client:
                for arguments in invalid:
                    with self.subTest(arguments=arguments):
                        result = await client.call_tool("get_legal_document", arguments)
                        self.assertTrue(result.is_error)
                        self.assertTrue(text_content(result))
                        self.assertIsNone(result.structured_content)
            get.assert_not_called()

    async def test_missing_document_and_domain_failure_are_tool_error_results(self):
        async with connected(DocumentCatalog(sample_documents())) as client:
            missing = await client.call_tool(
                "get_legal_document", {"document_id": "DEMO-MISSING"}
            )
            self.assertTrue(missing.is_error)
            self.assertIn("不存在", text_content(missing))
        catalog = DocumentCatalog(sample_documents())
        with patch.object(
            catalog, "search", side_effect=CatalogValidationError("测试资料查询失败。")
        ):
            async with connected(catalog) as client:
                failed = await client.call_tool(
                    "search_legal_documents", {"query": "合同"}
                )
        self.assertTrue(failed.is_error)
        self.assertIn("测试资料查询失败", text_content(failed))

    async def test_unknown_tool_is_a_tool_error_and_does_not_invoke_catalog_methods(
        self,
    ):
        catalog = DocumentCatalog(sample_documents())
        with (
            patch.object(catalog, "search") as search,
            patch.object(catalog, "get") as get,
        ):
            async with connected(catalog) as client:
                result = await client.call_tool("execute_python", {"code": "print(1)"})
        self.assertTrue(result.is_error)
        search.assert_not_called()
        get.assert_not_called()

    async def test_protocol_queries_cannot_import_agent_or_model_packages(self):
        forbidden = ("legal_search", "rsi_memory", "langgraph", "fastapi", "dotenv")
        for name in forbidden:
            with self.subTest(package=name):
                self.assertIsNone(
                    importlib.util.find_spec(name), f"{name} must not be installed"
                )
        async with connected(DocumentCatalog(sample_documents())) as client:
            await client.list_tools()
            search = self.structured(
                await client.call_tool(
                    "search_legal_documents",
                    {
                        "query": "合同 交付",
                        "jurisdiction": "纽约州",
                        "year_from": 2024,
                    },
                )
            )
            self.structured(
                await client.call_tool(
                    "get_legal_document",
                    {
                        "document_id": search["documents"][0]["id"],
                    },
                )
            )
        for name in forbidden:
            self.assertFalse(
                any(
                    module == name or module.startswith(name + ".")
                    for module in sys.modules
                )
            )
