import asyncio
import json
import os
import shutil
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import httpx
from lunar_api.search.ai import provider as provider_module
from lunar_api.search.ai.provider import Provider
from lunar_api.search.core.protocol import ServiceError

CONFIG = {'AI_BASE_URL': 'https://gateway.example/v1', 'AI_MODEL': 'controlled-model', 'AI_API_KEY': 'test-secret'}


class WaitingStream(httpx.AsyncByteStream):
    def __init__(self):
        self.entered, self.closed = asyncio.Event(), False

    async def __aiter__(self):
        try:
            yield b'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n'
            self.entered.set()
            await asyncio.Event().wait()
        finally:
            self.closed = True

    async def aclose(self):
        self.closed = True


class ProviderTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = Path(__file__).resolve().parents[1] / '.cache' / 'provider-tests'
        self.directory = self.root / str(uuid4())
        self.directory.mkdir(parents=True)

    async def asyncTearDown(self):
        self.assertEqual(self.directory.resolve().parent, self.root.resolve())
        shutil.rmtree(self.directory)

    def mock_client(self, handler):
        original = httpx.AsyncClient
        return patch.object(provider_module.httpx, 'AsyncClient', side_effect=lambda **kwargs: original(transport=httpx.MockTransport(handler), **kwargs))

    def test_compatibility_entry_points_keep_codepoint_and_completion_rules(self):
        provider = Provider(CONFIG)
        messages = [{'role': 'user', 'content': 'hello'}]
        self.assertEqual(provider.options(messages, False)['json'], {'model': 'controlled-model', 'messages': messages, 'stream': False})
        self.assertEqual(provider.options(messages, False)['headers'], {'Authorization': 'Bearer test-secret'})
        self.assertNotIn('test-secret', str(provider.public()))
        text = '😀' * 60000
        for finish in (None, 'stop'):
            self.assertEqual(provider.content({'choices': [{'message': {'content': text}, 'finish_reason': finish}]}), text)
        for content, finish in (('', 'stop'), ('  ', None), ('x' * 100001, 'stop'), ('partial', 'length')):
            with self.assertRaises(ServiceError) as error:
                provider.content({'choices': [{'message': {'content': content}, 'finish_reason': finish}]})
            self.assertEqual(error.exception.status, 502)
        with self.assertRaises(ServiceError) as error:
            Provider({}).options([], False)
        self.assertEqual(error.exception.status, 503)

    async def test_completion_uses_shared_wire_without_inheriting_transport_retries(self):
        calls = []
        def respond(request):
            calls.append(json.loads(request.content))
            self.assertEqual(request.headers['authorization'], 'Bearer test-secret')
            return httpx.Response(200, json={'choices': [{'message': {'content': 'complete'}, 'finish_reason': None}]})
        provider = Provider({**CONFIG, 'AI_MAX_RETRIES': '5'})
        with self.mock_client(respond):
            self.assertEqual(await provider.complete([{'role': 'user', 'content': 'hello'}]), 'complete')
        self.assertEqual(len(calls), 1)
        self.assertFalse(calls[0]['stream'])
        calls.clear()
        def failed(request):
            calls.append(request)
            return httpx.Response(503, text='SECRET upstream response')
        with self.mock_client(failed), self.assertRaises(ServiceError) as error:
            await provider.complete([])
        self.assertEqual(len(calls), 1)
        self.assertEqual(error.exception.status, 502)
        self.assertNotIn('SECRET', error.exception.message)

    async def test_sse_missing_index_and_non_sse_json_fallback_remain_compatible(self):
        provider = Provider(CONFIG)
        text = '😀' * 60000
        data = 'data: ' + json.dumps({'choices': [{'delta': {'content': text}}]}) + '\n\n'
        data += 'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
        with self.mock_client(lambda _request: httpx.Response(200, headers={'Content-Type': 'text/event-stream'}, text=data)):
            self.assertEqual([item async for item in provider.stream([])], [text])
        with self.mock_client(lambda _request: httpx.Response(200, json={'choices': [{'message': {'content': 'fallback'}, 'finish_reason': 'stop'}]})):
            self.assertEqual([item async for item in provider.stream([])], ['fallback'])
        with self.mock_client(lambda _request: httpx.Response(200, headers={'Content-Type': 'text/event-stream'}, text='data: {"choices":[{"delta":{"content":"partial"}}]}\n\n')), self.assertRaises(ServiceError) as error:
            _ = [item async for item in provider.stream([])]
        self.assertEqual(error.exception.status, 502)

    async def test_actual_task_cancellation_closes_stream_and_is_not_wrapped(self):
        stream, chunks = WaitingStream(), []
        async def consume():
            async for chunk in Provider(CONFIG).stream([]):
                chunks.append(chunk)
        with self.mock_client(lambda _request: httpx.Response(200, headers={'Content-Type': 'text/event-stream'}, stream=stream)):
            task = asyncio.create_task(consume())
            await asyncio.wait_for(stream.entered.wait(), 2)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual(chunks, ['partial'])
        self.assertTrue(stream.closed)
        early = WaitingStream()
        with self.mock_client(lambda _request: httpx.Response(200, headers={'Content-Type': 'text/event-stream'}, stream=early)):
            iterator = Provider(CONFIG).stream([])
            self.assertEqual(await anext(iterator), 'partial')
            await iterator.aclose()
        self.assertTrue(early.closed)

    def test_explicit_service_root_environment_chain_and_precedence(self):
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

    def test_environment_reference_cycles_are_rejected(self):
        (self.directory / '.env').write_text('AI_ENV_FILE=.env\n', encoding='utf-8')
        with patch.object(provider_module, 'SERVICE_ROOT', self.directory), patch.dict(os.environ, {}, clear=True), self.assertRaises(ValueError):
            Provider()
