import asyncio
import os
import shutil
import unittest
from itertools import pairwise
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
import lunar_gateway

from lunar_api.loop.ai import provider as provider_module
from lunar_api.loop.ai.agent import Agent
from lunar_api.loop.ai.provider import Provider
from lunar_api.loop.api.application import create_app
from lunar_api.loop.core.protocol import ServiceError
from lunar_api.loop.evolution.summary import model_identity
from lunar_api.loop.storage.store import Store, now

CONFIG = {'AI_BASE_URL': 'https://gateway.example/v1', 'AI_MODEL': 'controlled-model', 'AI_API_KEY': 'test-secret'}


class GatewayAdapterTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(__file__).resolve().parents[1] / '.cache' / 'gateway-adapter-tests'
        self.directory = self.root / str(uuid4())
        self.directory.mkdir(parents=True)

    async def asyncTearDown(self):
        self.assertEqual(self.directory.resolve().parent, self.root.resolve())
        shutil.rmtree(self.directory)

    def mock_client(self, handler):
        original = httpx.AsyncClient
        return patch.object(provider_module.httpx, 'AsyncClient', side_effect=lambda **kwargs: original(transport=httpx.MockTransport(handler), **kwargs))

    async def test_shared_completion_keeps_service_codepoint_finish_and_zero_retry_rules(self):
        calls = []
        content = '😀' * 60000
        def success(request):
            calls.append(request)
            self.assertEqual(request.headers['authorization'], 'Bearer test-secret')
            return httpx.Response(200, json={'choices': [{'message': {'content': content}, 'finish_reason': None}]})
        provider = Provider({**CONFIG, 'AI_MAX_RETRIES': '5'})
        with self.mock_client(success):
            self.assertEqual(await provider.complete([]), content)
        self.assertEqual(len(calls), 1)
        self.assertNotIn('test-secret', str(provider.public()))
        for content, finish in (('partial', 'length'), ('x' * 100001, 'stop'), (' ', 'stop')):
            with self.assertRaises(ServiceError) as failure:
                Provider.content({'choices': [{'message': {'content': content}, 'finish_reason': finish}]})
            self.assertEqual(failure.exception.status, 502)
        calls.clear()
        def unavailable(request):
            calls.append(request)
            return httpx.Response(429, text='SECRET upstream body')
        with self.mock_client(unavailable), self.assertRaises(ServiceError) as failure:
            await provider.complete([])
        self.assertEqual(len(calls), 1)
        self.assertNotIn('SECRET', failure.exception.message)

    async def test_stream_cancellation_propagates_and_closes_real_async_body(self):
        entered, closed = asyncio.Event(), asyncio.Event()
        class Body(httpx.AsyncByteStream):
            async def __aiter__(self):
                try:
                    yield b'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n'
                    entered.set()
                    await asyncio.Event().wait()
                finally:
                    closed.set()
            async def aclose(self):
                closed.set()
        async def consume():
            return [part async for part in Provider(CONFIG).stream([])]
        with self.mock_client(lambda _request: httpx.Response(200, headers={'Content-Type': 'text/event-stream'}, stream=Body())):
            task = asyncio.create_task(consume())
            await asyncio.wait_for(entered.wait(), 2)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertTrue(closed.is_set())
        closed.clear()
        with self.mock_client(lambda _request: httpx.Response(200, headers={'Content-Type': 'text/event-stream'}, stream=Body())):
            iterator = Provider(CONFIG).stream([])
            self.assertEqual(await anext(iterator), 'partial')
            await iterator.aclose()
        self.assertTrue(closed.is_set())

    def test_relative_references_use_declaring_file_and_environment_override(self):
        nested = self.directory / 'config' / 'nested'
        nested.mkdir(parents=True)
        (self.directory / '.env').write_text('AI_ENV_FILE=config/base.env\nAI_MODEL=local\n', encoding='utf-8')
        (nested.parent / 'base.env').write_text('AI_ENV_FILE=nested/shared.env\nAI_MODEL=base\n', encoding='utf-8')
        (nested / 'shared.env').write_text('AI_BASE_URL=https://inherited.example/v1\nAI_API_KEY=inherited-secret\n', encoding='utf-8')
        override = self.directory / 'override.env'
        override.write_text('AI_MODEL=override\n', encoding='utf-8')
        with patch.object(provider_module, 'SERVICE_ROOT', self.directory), patch.dict(os.environ, {}, clear=True):
            inherited = Provider()
            self.assertEqual(inherited.model, 'local')
            self.assertEqual(inherited.endpoint, 'https://inherited.example/v1')
            with patch.dict(os.environ, {'AI_ENV_FILE': str(override)}):
                self.assertEqual(Provider().model, 'override')
                with patch.dict(os.environ, {'AI_MODEL': 'environment'}):
                    self.assertEqual(Provider().model, 'environment')
        self.assertNotIn('inherited-secret', str(inherited.public()))

    def test_cycle_and_five_file_config_chains_are_rejected(self):
        local = self.directory / '.env'
        local.write_text('AI_ENV_FILE=.env\n', encoding='utf-8')
        with patch.object(provider_module, 'SERVICE_ROOT', self.directory), patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                Provider()
            paths = [local, *(self.directory / f'{index}.env' for index in range(1, 5))]
            for first, second in pairwise(paths):
                first.write_text(f'AI_ENV_FILE={second.name}\n', encoding='utf-8')
            paths[-1].write_text('AI_MODEL=last\n', encoding='utf-8')
            with self.assertRaises(ValueError):
                Provider()
            paths[-2].write_text('AI_MODEL=fourth\n', encoding='utf-8')
            self.assertEqual(Provider().model, 'fourth')


    def test_shared_transport_changes_model_compatibility_without_rewriting_strategy(self):
        store = Store(self.directory / 'identity')
        ai = Agent(Provider(CONFIG))
        app = create_app(store, ai)
        repository = app.state.loop.evolution.repository
        original = model_identity(ai)
        head = repository.head()
        candidate = {'id': 'shared-transport-strategy', 'instruction': 'Controlled validated instruction',
                     'parentId': head['id'], 'model': original}
        repository.finish({'id': 'shared-transport-validation', 'createdAt': now(), 'baseStrategy': head}, candidate)
        self.assertEqual(app.state.loop.evolution.active()['id'], candidate['id'])
        with patch.object(lunar_gateway, 'implementation_fingerprint', return_value='f' * 64):
            changed = model_identity(ai)
            self.assertNotEqual(changed, original)
            self.assertEqual(changed['model'], original['model'])
            self.assertEqual(app.state.loop.evolution.active()['id'], 'baseline-v0')
        self.assertEqual(repository.head()['id'], candidate['id'])
        self.assertEqual(repository.head()['model'], original)
