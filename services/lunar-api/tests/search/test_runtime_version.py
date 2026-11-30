import unittest
from unittest.mock import patch
from uuid import uuid4
import httpx
import lunar_gateway
from lunar_api.search.api import create_app
from lunar_api.search.core import protocol as protocol_module
from lunar_api.search.search import chat as chat_module
from lunar_api.search.search import graph as graph_module
from tests.search import test_agent as fixtures

class RuntimeVersionTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.BusinessTests.asyncSetUp
    asyncTearDown = fixtures.BusinessTests.asyncTearDown
    implementation_modules = (graph_module, chat_module, protocol_module)
    def app_with_source(self, module, content):
        # Only the source inspected for the fingerprint changes. Nothing is imported
        # or executed from these temporary files, and real repository files stay intact.
        source = self.directory / f"implementation-{uuid4()}.py"
        source.write_text(content, encoding="utf-8")
        with patch.object(module, "__file__", str(source)):
            return create_app(self.repository, self.provider)

    async def state_for(self, app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:4321"
        ) as client:
            response = await client.get("/api/legal/state")
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    async def test_same_source_is_stable_and_each_execution_implementation_changes_runtime(
        self,
    ):
        for module in self.implementation_modules:
            with self.subTest(module=module.__name__):
                first = await self.state_for(
                    self.app_with_source(module, "# original implementation\n")
                )
                same = await self.state_for(
                    self.app_with_source(module, "# original implementation\n")
                )
                changed = await self.state_for(
                    self.app_with_source(module, "# revised implementation\n")
                )
                self.assertEqual(first["runtimeVersion"], same["runtimeVersion"])
                self.assertNotEqual(first["runtimeVersion"], changed["runtimeVersion"])
                self.assertEqual(first["model"], changed["model"])
                self.assertEqual(first["suiteVersion"], changed["suiteVersion"])
        self.assertEqual(self.provider.calls, [])


    async def test_shared_gateway_change_invalidates_runtime_identity_without_model_calls(self):
        before=await self.state_for(create_app(self.repository,self.provider))
        with patch.object(lunar_gateway,'implementation_fingerprint',return_value='changed-gateway'):
            changed=await self.state_for(create_app(self.repository,self.provider))
        self.assertNotEqual(before['runtimeVersion'],changed['runtimeVersion'])
        self.assertNotEqual(before['localRuntimeVersion'],changed['localRuntimeVersion'])
        self.assertEqual(self.provider.calls,[])
