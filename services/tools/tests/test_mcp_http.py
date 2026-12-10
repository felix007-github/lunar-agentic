"""MCP clients use a real loopback HTTP process; no ASGI transport shortcuts."""

import asyncio
import http.client
import json
import sys
import unittest
from pathlib import Path

from mcp import Client

try:
    from .support import (
        ProcessWorkspace,
        assert_independent_install,
        available_port,
        wait_for_port,
    )
except ImportError:
    from support import (
        ProcessWorkspace,
        assert_independent_install,
        available_port,
        wait_for_port,
    )


class MCPHTTPTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        assert_independent_install(self)
        self.workspace = ProcessWorkspace()
        self.port = available_port()
        self.url = f"http://127.0.0.1:{self.port}/mcp"
        self.process = self.workspace.launch(
            sys.executable,
            "-I",
            "-B",
            str(Path(__file__).with_name("fixtures.py")),
            "--port",
            str(self.port),
        )
        await asyncio.to_thread(
            wait_for_port, self.process, self.port, self.workspace.diagnostics
        )

    async def asyncTearDown(self):
        try:
            self.workspace.stop()
            self.workspace.assert_readonly(self)
        finally:
            self.workspace.close()
        self.assertIsNotNone(self.process.returncode)

    async def exercise_client(self, mode):
        async with Client(
            self.url, mode=mode, cache=None, read_timeout_seconds=10
        ) as client:
            self.assertIsNotNone(client.server_info)
            self.assertTrue(client.protocol_version)
            manifest = json.loads(
                (await client.read_resource("legal://catalog/manifest"))
                .contents[0]
                .text
            )
            self.assertEqual(manifest["contract"], "legal-tools/v2")
            self.assertEqual(len(manifest["documents"]), 10)
            tools = {tool.name for tool in (await client.list_tools()).tools}
            self.assertEqual(tools, {"search_legal_documents", "get_legal_document"})
            result = await client.call_tool(
                "search_legal_documents",
                {
                    "query": "合同 交付",
                    "jurisdiction": "纽约州",
                    "year_from": 2024,
                },
            )
            self.assertFalse(result.is_error)
            data = result.structured_content
            self.assertEqual(data["count"], 1)
            self.assertEqual(data["catalogFingerprint"], manifest["fingerprint"])
            self.assertNotIn("text", data["documents"][0])
            document_id = data["documents"][0]["id"]
            for name, arguments in (
                ("search_legal_documents", {"query": "合同", "limit": True}),
                ("get_legal_document", {"document_id": "missing"}),
                ("run_agent", {}),
            ):
                self.assertTrue((await client.call_tool(name, arguments)).is_error)
            opened = await client.call_tool(
                "get_legal_document", {"document_id": document_id}
            )
            self.assertFalse(
                opened.is_error, "tool errors must leave this HTTP client usable"
            )
            self.assertEqual(opened.structured_content["document"]["id"], document_id)
            self.assertIn("合成", opened.structured_content["document"]["text"])
            return data

    async def test_modern_and_legacy_clients_work_concurrently_without_a_shared_session(
        self,
    ):
        modern, legacy = await asyncio.gather(
            self.exercise_client("auto"), self.exercise_client("legacy")
        )
        self.assertEqual(modern, legacy)
        # A fresh third client still works after both connections have closed.
        self.assertEqual(await self.exercise_client("auto"), modern)

    async def test_default_module_http_has_no_documents_or_demo_access(self):
        port = available_port()
        process = self.workspace.launch(
            sys.executable, "-I", "-B", "-m", "lunar_tools", "--port", str(port)
        )
        await asyncio.to_thread(
            wait_for_port, process, port, self.workspace.diagnostics
        )
        async with Client(
            f"http://127.0.0.1:{port}/mcp",
            mode="legacy",
            cache=None,
            read_timeout_seconds=10,
        ) as client:
            manifest = json.loads(
                (await client.read_resource("legal://catalog/manifest"))
                .contents[0]
                .text
            )
            self.assertEqual(manifest["documents"], [])
            search = await client.call_tool(
                "search_legal_documents", {"query": "合同 交付"}
            )
            self.assertFalse(search.is_error)
            self.assertEqual(search.structured_content["documents"], [])
            self.assertEqual(search.structured_content["count"], 0)
            self.assertEqual(
                search.structured_content["catalogFingerprint"], manifest["fingerprint"]
            )
            missing = await client.call_tool(
                "get_legal_document", {"document_id": "DEMO-DELIVERY-1"}
            )
            self.assertTrue(missing.is_error)

    def raw_request(self, headers=None, body=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            connection.request(
                "POST",
                "/mcp",
                body=json.dumps(
                    body
                    or {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/list",
                        "params": {},
                    }
                ),
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json, text/event-stream",
                    **(headers or {}),
                },
            )
            response = connection.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            connection.close()

    async def test_exact_host_and_no_browser_origin_are_enforced_before_protocol_dispatch(
        self,
    ):
        for host in (
            "attacker.example",
            "127.0.0.1.evil:" + str(self.port),
            "127.0.0.1:1",
        ):
            with self.subTest(host=host):
                status, _, _ = await asyncio.to_thread(self.raw_request, {"Host": host})
                self.assertEqual(status, 421)
        for origin in (
            "https://attacker.example",
            f"http://127.0.0.1:{self.port}",
            "null",
        ):
            with self.subTest(origin=origin):
                status, headers, _ = await asyncio.to_thread(
                    self.raw_request, {"Origin": origin}
                )
                self.assertEqual(status, 403)
                self.assertNotIn(
                    "access-control-allow-origin",
                    {key.lower(): value for key, value in headers.items()},
                )
        await self.exercise_client("legacy")

    async def test_stateless_http_has_no_cookie_or_mcp_session_identifier(self):
        status, headers, body = await asyncio.to_thread(self.raw_request)
        self.assertEqual(status, 200, body)
        lowered = {key.lower(): value for key, value in headers.items()}
        self.assertNotIn("mcp-session-id", lowered)
        self.assertNotIn("set-cookie", lowered)
        self.assertIn("application/json", lowered.get("content-type", ""))
        self.assertEqual(json.loads(body)["jsonrpc"], "2.0")


if __name__ == "__main__":
    unittest.main()
