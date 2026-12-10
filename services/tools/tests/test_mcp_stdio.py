"""Real module and installed-script MCP stdio clients, without HTTP or a model."""

import json
import os
import shutil
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from mcp import Client
from mcp.client import stdio
from mcp.client.stdio import StdioServerParameters
from mcp.types import TextContent

try:
    from .support import assert_independent_install
except ImportError:
    from support import assert_independent_install


class MCPStdioTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        assert_independent_install(self)
        self.root = Path(__file__).resolve().parents[1] / ".cache" / "tests"
        self.directory = self.root / str(uuid4())
        self.directory.mkdir(parents=True)
        # An accidental model or HTTP startup must fail instead of using local credentials.
        self.invalid_config = self.directory / "invalid-model-config.env"
        self.invalid_config.write_text(
            "AI_ENV_FILE=invalid-model-config.env\n", encoding="utf-8"
        )
        (self.directory / ".env").write_text(
            "LEGAL_SEARCH_PORT=not-an-http-port\n", encoding="utf-8"
        )
        self.environment = {
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
            "AI_ENV_FILE": str(self.invalid_config),
            "AI_GATEWAY_ENDPOINT": "not-a-model-url",
            "AI_BASE_URL": "not-a-model-url",
            "AI_API_KEY": "test-not-a-secret",
            "AI_GATEWAY_TENANT_KEY": "test-not-a-secret",
            "LEGAL_SEARCH_PORT": "not-an-http-port",
            "LEGAL_DATA_DIR": str(self.directory / "forbidden-business-data"),
            # The SDK only inherits its documented OS allowlist; redirect profile/config roots too.
            "HOME": str(self.directory),
            "USERPROFILE": str(self.directory),
            "APPDATA": str(self.directory),
            "LOCALAPPDATA": str(self.directory),
        }

    async def asyncTearDown(self):
        self.assertEqual(self.directory.resolve().parent, self.root.resolve())
        shutil.rmtree(self.directory)

    def structured(self, result):
        text = "\n".join(
            block.text for block in result.content if isinstance(block, TextContent)
        )
        self.assertFalse(result.is_error, text)
        self.assertIsInstance(result.structured_content, dict)
        self.assertIs(result.structured_content["synthetic"], True)
        self.assertIn("合成", result.structured_content["limitation"])
        return result.structured_content

    async def exercise_stdio(self, command, args, mode, *, populated=False):
        parameters = StdioServerParameters(
            command=str(command),
            args=args,
            cwd=self.directory,
            env=self.environment,
            encoding="utf-8",
            encoding_error_handler="strict",
        )
        processes = []
        spawn = stdio._create_platform_compatible_process

        async def observe_spawn(*args, **kwargs):
            process = await spawn(*args, **kwargs)
            processes.append(process)
            return process

        # Observe actual pipe parsing and the real child; do not replace the transport or server.
        with (
            (self.directory / "server-stderr.txt").open(
                "w+", encoding="utf-8"
            ) as errors,
            patch.object(stdio, "_parse_line", wraps=stdio._parse_line) as frames,
            patch.object(
                stdio, "_create_platform_compatible_process", side_effect=observe_spawn
            ),
        ):
            async with Client(
                stdio.stdio_client(parameters, errlog=errors),
                mode=mode,
                cache=None,
                read_timeout_seconds=10,
            ) as client:
                self.assertTrue(client.protocol_version)
                self.assertIsNotNone(client.server_info)
                manifest = json.loads(
                    (await client.read_resource("legal://catalog/manifest"))
                    .contents[0]
                    .text
                )
                self.assertEqual(manifest["contract"], "legal-tools/v2")
                self.assertEqual(len(manifest["documents"]), 10 if populated else 0)
                self.assertTrue(
                    all("text" not in document for document in manifest["documents"])
                )
                tools = {tool.name: tool for tool in (await client.list_tools()).tools}
                self.assertEqual(
                    set(tools), {"search_legal_documents", "get_legal_document"}
                )
                for tool in tools.values():
                    self.assertIs(tool.annotations.read_only_hint, True)
                    self.assertIs(tool.annotations.destructive_hint, False)
                    self.assertIs(tool.input_schema["additionalProperties"], False)

                default = self.structured(
                    await client.call_tool(
                        "search_legal_documents", {"query": "合同 交付"}
                    )
                )
                self.assertEqual(default["count"], 2 if populated else 0)
                if not populated:
                    self.assertEqual(default["documents"], [])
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
                self.assertEqual(
                    search["filters"], {"jurisdiction": "纽约州", "year_from": 2024}
                )
                self.assertEqual(search["count"], 1 if populated else 0)
                self.assertEqual(search["catalogFingerprint"], manifest["fingerprint"])
                self.assertEqual(search["queryExpression"], '"合同" AND "交付"')
                if populated:
                    metadata = search["documents"][0]
                    self.assertEqual(metadata["id"], "DEMO-DELIVERY-3")
                    self.assertEqual(metadata["jurisdiction"], "纽约州")
                    self.assertNotIn(
                        "text",
                        metadata,
                        "search returns metadata rather than document bodies",
                    )
                    document = self.structured(
                        await client.call_tool(
                            "get_legal_document", {"document_id": metadata["id"]}
                        )
                    )["document"]
                    self.assertEqual({key: document[key] for key in metadata}, metadata)
                    self.assertIn("合成", document["text"])
                else:
                    self.assertEqual(search["documents"], [])
                    self.assertTrue(
                        (
                            await client.call_tool(
                                "get_legal_document", {"document_id": "DEMO-DELIVERY-3"}
                            )
                        ).is_error
                    )

                invalid_calls = [
                    ("search_legal_documents", {"query": "合同", "limit": True}),
                    ("search_legal_documents", {"query": "合同", "year_from": "2024"}),
                    (
                        "search_legal_documents",
                        {"query": "合同", "unexpected": "rejected"},
                    ),
                    ("get_legal_document", {}),
                    ("get_legal_document", {"document_id": "DEMO-MISSING"}),
                    ("execute_python", {"code": "not executable"}),
                ]
                for name, arguments in invalid_calls:
                    with self.subTest(tool=name, arguments=arguments):
                        result = await client.call_tool(name, arguments)
                        self.assertTrue(result.is_error)
                        self.assertTrue(
                            any(
                                isinstance(block, TextContent) and block.text
                                for block in result.content
                            )
                        )
                # Tool errors are results, not a reason to corrupt or terminate the stdio session.
                if populated:
                    recovered = self.structured(
                        await client.call_tool(
                            "get_legal_document", {"document_id": metadata["id"]}
                        )
                    )
                    self.assertEqual(recovered["document"], document)
                else:
                    recovered = self.structured(
                        await client.call_tool(
                            "search_legal_documents", {"query": "合同 交付"}
                        )
                    )
                    self.assertEqual(recovered, default)

            errors.flush()
            errors.seek(0)
            diagnostics = errors.read()
            self.assertNotIn("Traceback", diagnostics)
            self.assertGreater(len(frames.call_args_list), 0)
            for frame in frames.call_args_list:
                message = json.loads(frame.args[0])
                self.assertIsInstance(message, dict)
                self.assertEqual(
                    message["jsonrpc"],
                    "2.0",
                    "stdout must contain only newline-delimited MCP frames",
                )
            self.assertEqual(len(processes), 1)
            self.assertEqual(
                processes[0].returncode,
                0,
                "the server must exit cleanly when its input closes",
            )

        self.assertFalse((self.directory / "forbidden-business-data").exists())
        self.assertEqual(list(self.directory.rglob("*.sqlite3")), [])
        self.assertEqual(list(self.directory.rglob("*.db")), [])
        self.assertEqual(
            {path.name for path in self.directory.iterdir()},
            {
                ".env",
                "invalid-model-config.env",
                "server-stderr.txt",
            },
            "read-only MCP calls must not create runtime state or load model configuration",
        )

    async def test_module_stdio_initializes_lists_calls_and_exits_from_an_unrelated_directory(
        self,
    ):
        await self.exercise_stdio(
            sys.executable,
            ["-I", "-B", "-m", "lunar_tools", "--transport", "stdio"],
            mode="legacy",
        )

    async def test_installed_console_script_supports_real_stdio_discovery_and_calls(
        self,
    ):
        script = Path(sys.executable).with_name(
            "tools.exe" if os.name == "nt" else "tools"
        )
        self.assertTrue(
            script.is_file(),
            "uv sync --locked must install the tools console entry point",
        )
        await self.exercise_stdio(script, ["--transport", "stdio"], mode="auto")

    async def test_explicit_sample_catalog_supports_real_stdio_search_and_document_reads(
        self,
    ):
        await self.exercise_stdio(
            sys.executable,
            ["-I", "-B", str(Path(__file__).with_name("fixtures.py"))],
            mode="legacy",
            populated=True,
        )


if __name__ == "__main__":
    unittest.main()
