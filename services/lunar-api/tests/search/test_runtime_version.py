import asyncio
import copy
import unittest
from unittest.mock import patch
from uuid import uuid4

import httpx
import lunar_gateway
from lunar_api.search.api import create_app
from lunar_api.search.core import protocol as protocol_module
from lunar_api.search.infrastructure.tools_client import ToolsClient
from lunar_api.search.search import chat as chat_module
from lunar_api.search.search import graph as graph_module
from lunar_api.search.search.tools import BASE_SKILL

from tests.search import test_agent as fixtures
from tests.search.tools_service import ToolsServer
from tests.search.runtime_peer import RuntimePeer


class RuntimeVersionTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.BusinessTests.asyncSetUp
    asyncTearDown = fixtures.BusinessTests.asyncTearDown

    implementation_modules = (graph_module, chat_module, protocol_module)

    async def test_shared_gateway_change_rejects_old_publication_replay_and_recovery(self):
        original = (await self.client.get('/api/legal/state')).json()
        response = await self.client.post('/api/legal/search', json={'taskId': 'ny-delivery'})
        self.assertEqual(response.status_code, 200, response.text)
        source = response.json()
        chat_id = self.repository.create_conversation()['id']
        request_id = str(uuid4())
        with patch.object(self.repository, 'finish_turn', side_effect=OSError('controlled commit interruption')):
            pending = await self.client.post('/api/legal/chat', json={
                'conversationId': chat_id, 'requestId': request_id,
                'message': '纽约州2024年以后的合同交付资料。',
            })
        self.assertEqual(pending.status_code, 503, pending.text)
        self.assertEqual(self.repository.run(request_id)['status'], 'interrupted')
        candidate = {**copy.deepcopy(BASE_SKILL), 'id': 'legal-skill-shared-gateway',
                     'parentId': original['currentSkill']['id'], 'model': original['model'],
                     'runtimeVersion': original['runtimeVersion']}
        publication = {'skill': candidate, 'expectedHead': {key: original['currentSkill'][key] for key in ('id', 'revision')},
                       'model': original['model'], 'runtimeVersion': original['runtimeVersion'],
                       'suiteVersion': original['suiteVersion'], 'gatePassed': True, 'runId': 'shared-gateway-validation'}
        async with self.peer(self.app) as peer:
            published = await peer.post('/internal/publish', json=publication)
        self.assertEqual(published.status_code, 200, published.text)
        calls = len(self.provider.calls)
        with patch.object(lunar_gateway, 'implementation_fingerprint', return_value='f' * 64):
            changed_app = create_app(self.repository, self.provider)
        changed = await self.state_for(changed_app)
        self.assertNotEqual(changed['localRuntimeVersion'], original['localRuntimeVersion'])
        self.assertNotEqual(changed['runtimeVersion'], original['runtimeVersion'])
        self.assertEqual(changed['currentSkill']['id'], BASE_SKILL['id'])
        self.assertEqual(changed['publishedSkill']['id'], candidate['id'])
        async with self.peer(changed_app) as peer:
            rejected = await peer.post('/internal/publish', json=publication)
            self.assertEqual(rejected.status_code, 409)
            replay = await peer.post('/internal/replay', json={'requestId': source['id'], 'skill': changed['currentSkill'],
                                                              'replayVersion': changed['replayVersion']})
            self.assertEqual(replay.status_code, 409)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=changed_app), base_url='http://127.0.0.1:4321',
                                     headers={'Origin': 'http://127.0.0.1:5000'}) as client:
            status = (await client.get(f'/api/legal/chat/requests/{request_id}/run')).json()
            self.assertFalse(status['resumable'])
            self.assertEqual((await client.post(f'/api/legal/chat/requests/{request_id}/resume', json={})).status_code, 409)
        self.assertEqual(len(self.provider.calls), calls)
        self.assertEqual(self.repository.execution(source['id'])['runtimeVersion'], original['runtimeVersion'])
        self.assertEqual(self.repository.run(request_id)['snapshot']['runtimeVersion'], original['runtimeVersion'])

    async def test_publish_rechecks_busy_state_after_awaiting_remote_manifest(self):
        original = (await self.client.get("/api/legal/state")).json()
        head = self.repository.head()
        candidate = {
            **copy.deepcopy(BASE_SKILL),
            "id": "legal-skill-racing-publication",
            "parentId": head["id"],
            "model": original["model"],
            "runtimeVersion": original["runtimeVersion"],
        }
        publication = {
            "skill": candidate,
            "expectedHead": {key: head[key] for key in ("id", "revision")},
            "model": original["model"],
            "runtimeVersion": original["runtimeVersion"],
            "suiteVersion": original["suiteVersion"],
            "gatePassed": True,
            "runId": "racing-publish",
        }
        manifest_started, release_manifest = asyncio.Event(), asyncio.Event()
        model_started, release_model = asyncio.Event(), asyncio.Event()
        manifest = self.app.state.search.tools_client.manifest
        complete = self.provider.complete
        first = True

        async def delayed_manifest():
            nonlocal first
            if first:
                first = False
                manifest_started.set()
                await release_manifest.wait()
            return await manifest()

        async def blocked_model(messages):
            model_started.set()
            await release_model.wait()
            return await complete(messages)

        self.provider.complete = blocked_model
        tasks = []
        with patch.object(
            self.app.state.search.tools_client, "manifest", side_effect=delayed_manifest
        ):
            async with self.peer(self.app) as peer:
                try:
                    publishing = asyncio.create_task(
                        peer.post("/internal/publish", json=publication)
                    )
                    tasks.append(publishing)
                    await asyncio.wait_for(manifest_started.wait(), 5)
                    searching = asyncio.create_task(
                        self.client.post("/api/legal/search", json={"taskId": "ny-delivery"})
                    )
                    tasks.append(searching)
                    await asyncio.wait_for(model_started.wait(), 5)
                    release_manifest.set()
                    refused = await asyncio.wait_for(publishing, 5)
                    self.assertEqual(refused.status_code, 409, refused.text)
                    self.assertEqual(self.repository.head(), head)
                    release_model.set()
                    response = await asyncio.wait_for(searching, 5)
                    self.assertEqual(response.status_code, 200, response.text)
                finally:
                    release_manifest.set()
                    release_model.set()
                    for task in tasks:
                        if not task.done():
                            task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)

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

    def peer(self, app):
        return RuntimePeer(app)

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

    async def test_old_published_candidate_falls_back_after_execution_implementation_changes(
        self,
    ):
        original = (await self.client.get("/api/legal/state")).json()
        candidate = {
            **copy.deepcopy(BASE_SKILL),
            "id": "legal-skill-runtime-candidate",
            "parentId": original["currentSkill"]["id"],
            "model": original["model"],
            "runtimeVersion": original["runtimeVersion"],
        }
        candidate["steps"][0]["bindConstraints"] = True
        async with self.peer(self.app) as peer:
            response = await peer.post(
                "/internal/publish",
                json={
                    "skill": candidate,
                    "expectedHead": {
                        key: original["currentSkill"][key] for key in ("id", "revision")
                    },
                    "model": original["model"],
                    "runtimeVersion": original["runtimeVersion"],
                    "suiteVersion": original["suiteVersion"],
                    "gatePassed": True,
                    "runId": "runtime-version-publication-test",
                },
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["currentSkill"]["id"], candidate["id"])

        for module in self.implementation_modules:
            with self.subTest(module=module.__name__):
                updated = await self.state_for(
                    self.app_with_source(module, "# changed after validation\n")
                )
                self.assertNotEqual(
                    updated["runtimeVersion"], original["runtimeVersion"]
                )
                self.assertEqual(updated["currentSkill"]["id"], BASE_SKILL["id"])
                self.assertTrue(updated["currentSkill"]["fallbackReason"])
                self.assertEqual(updated["publishedSkill"]["id"], candidate["id"])
                self.assertEqual(
                    updated["publishedSkill"]["validationRunId"],
                    "runtime-version-publication-test",
                )
        self.assertEqual(self.provider.calls, [])

    async def test_old_source_replay_is_rejected_before_model_call_after_implementation_changes(
        self,
    ):
        response = await self.client.post("/api/legal/search", json={"taskId": "ny-delivery"})
        self.assertEqual(response.status_code, 200, response.text)
        source = response.json()
        calls_before = len(self.provider.calls)
        self.assertEqual(calls_before, 1)

        for module in self.implementation_modules:
            with self.subTest(module=module.__name__):
                updated_app = self.app_with_source(
                    module, "# changed after original request\n"
                )
                updated = await self.state_for(updated_app)
                self.assertNotEqual(updated["runtimeVersion"], source["runtimeVersion"])
                async with self.peer(updated_app) as peer:
                    replay = await peer.post(
                        "/internal/replay",
                        json={
                            "requestId": source["id"],
                            "skill": updated["currentSkill"],
                            "replayVersion": updated["replayVersion"],
                        },
                    )
                self.assertEqual(replay.status_code, 409, replay.text)
                self.assertEqual(len(self.provider.calls), calls_before)

    async def test_domain_library_change_invalidates_publication_replay_and_saved_recovery(
        self,
    ):
        original = (await self.client.get("/api/legal/state")).json()
        source_response = await self.client.post(
            "/api/legal/search", json={"taskId": "ny-delivery"}
        )
        self.assertEqual(source_response.status_code, 200, source_response.text)
        source = source_response.json()
        chat_id = self.repository.create_conversation()["id"]
        request_id = str(uuid4())
        with patch.object(
            self.repository,
            "finish_turn",
            side_effect=OSError("simulated business commit interruption"),
        ):
            pending = await self.client.post(
                "/api/legal/chat",
                json={
                    "conversationId": chat_id,
                    "requestId": request_id,
                    "message": "纽约州2024年以后的合同交付资料。",
                },
            )
        self.assertEqual(pending.status_code, 503, pending.text)
        self.assertEqual(self.repository.run(request_id)["status"], "interrupted")
        self.assertTrue(
            (await self.client.get(f"/api/legal/chat/requests/{request_id}/run")).json()[
                "resumable"
            ]
        )
        candidate = {
            **copy.deepcopy(BASE_SKILL),
            "id": "legal-skill-domain-candidate",
            "parentId": original["currentSkill"]["id"],
            "model": original["model"],
            "runtimeVersion": original["runtimeVersion"],
        }
        async with self.peer(self.app) as peer:
            published = await peer.post(
                "/internal/publish",
                json={
                    "skill": candidate,
                    "expectedHead": {
                        key: original["currentSkill"][key] for key in ("id", "revision")
                    },
                    "model": original["model"],
                    "runtimeVersion": original["runtimeVersion"],
                    "suiteVersion": original["suiteVersion"],
                    "gatePassed": True,
                    "runId": "domain-fingerprint-validation",
                },
            )
        self.assertEqual(published.status_code, 200, published.text)
        calls_before = len(self.provider.calls)
        changed_tools = ToolsServer(
            control={"variant": "changed remote catalog"}
        ).start()
        self.addCleanup(changed_tools.close)
        updated_app = create_app(
            self.repository,
            self.provider,
            tools_client=ToolsClient(url=changed_tools.url),
        )
        updated = await self.state_for(updated_app)
        self.assertNotEqual(updated["runtimeVersion"], original["runtimeVersion"])
        self.assertEqual(updated["currentSkill"]["id"], BASE_SKILL["id"])
        self.assertTrue(updated["currentSkill"]["fallbackReason"])
        self.assertEqual(updated["publishedSkill"]["id"], candidate["id"])
        async with self.peer(updated_app) as peer:
            replay = await peer.post(
                "/internal/replay",
                json={
                    "requestId": source["id"],
                    "skill": updated["currentSkill"],
                    "replayVersion": updated["replayVersion"],
                },
            )
        self.assertEqual(replay.status_code, 409, replay.text)
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=updated_app),
            base_url="http://127.0.0.1:4321",
            headers={"Origin": "http://127.0.0.1:5000"},
        ) as client:
            status = await client.get(f"/api/legal/chat/requests/{request_id}/run")
            self.assertEqual(status.status_code, 200, status.text)
            self.assertFalse(status.json()["resumable"])
            resume = await client.post(
                f"/api/legal/chat/requests/{request_id}/resume", json={}
            )
        self.assertEqual(resume.status_code, 409, resume.text)
        self.assertEqual(len(self.provider.calls), calls_before)
        self.assertEqual(self.repository.run(request_id)["status"], "interrupted")
