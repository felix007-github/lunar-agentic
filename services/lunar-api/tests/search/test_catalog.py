"""Graph tools consume the remote MCP capability and preserve business trace shapes."""

import importlib.util
import unittest

from lunar_api.search.core.protocol import ServiceError
from lunar_api.search.infrastructure.tools_client import ToolsClient
from lunar_api.search.search.tools import BASE_SKILL, LegalTools, task_for

from tests.search.tools_service import ToolsServer, ensure_tools


class CatalogToolCompatibilityTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        ensure_tools()

    async def test_protocol_errors_are_translated_at_the_remote_tool_boundary(self):
        async with ToolsClient().session() as session:
            with self.assertRaises(ServiceError) as raised:
                await session.search("合同", year_from=-1)
            self.assertEqual(raised.exception.status, 502)
            with self.assertRaises(ServiceError) as missing:
                await session.get("DOES-NOT-EXIST")
            self.assertEqual(missing.exception.status, 502)
            self.assertTrue((await session.search("合同"))["documents"])

    async def test_search_tool_keeps_unbound_baseline_and_scoped_trace_contracts(self):
        task = task_for("ny-delivery")
        for bound, expected in (
            (False, ["DEMO-DELIVERY-1", "DEMO-DELIVERY-2"]),
            (True, ["DEMO-DELIVERY-3"]),
        ):
            with self.subTest(bound=bound):
                async with ToolsClient().session() as session:
                    tools = LegalTools(session)
                    step = {**BASE_SKILL["steps"][0], "bindConstraints": bound}
                    selected, opened, trace = await tools.execute_step(
                        task, step, [], [], 0
                    )
                    self.assertEqual([row["id"] for row in selected], expected)
                    self.assertTrue(all("text" not in row for row in selected))
                    self.assertEqual(opened, [])
                    filters = (
                        {
                            "jurisdiction": task["jurisdiction"],
                            "yearFrom": task["yearFrom"],
                        }
                        if bound
                        else {}
                    )
                    self.assertEqual(
                        trace["input"],
                        {
                            "query": '"合同" AND "交付"',
                            "filters": filters,
                            "limit": 2,
                            "engine": "SQLite FTS5",
                        },
                    )
                    self.assertEqual(
                        trace["output"]["documents"],
                        [
                            {
                                key: row[key]
                                for key in ("id", "title", "jurisdiction", "year")
                            }
                            for row in selected
                        ],
                    )
                    _, opened, opened_trace = await tools.execute_step(
                        task, {"tool": "open_documents"}, selected, [], 1
                    )
                    self.assertEqual([row["id"] for row in opened], expected)
                    self.assertTrue(all(row["text"] for row in opened))
                    self.assertEqual(opened_trace["input"], {"documentIds": expected})

    async def test_available_evaluation_uses_manifest_without_fetching_document_bodies(
        self,
    ):
        server = ToolsServer().start()
        self.addCleanup(server.close)
        async with ToolsClient(url=server.url).session() as session:
            available = LegalTools(session).available(task_for("ny-delivery"))
            self.assertEqual([row["id"] for row in available], ["DEMO-DELIVERY-3"])
            self.assertNotIn("text", available[0])
        self.assertEqual(server.calls(), [])
        for name in ("lunar_tools", "legal_tools", "legal_tools_mcp"):
            self.assertIsNone(
                importlib.util.find_spec(name),
                "Agent must not install or import Tools implementation",
            )
