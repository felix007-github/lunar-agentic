"""Cross-module delivery keeps durable ownership after removing self HTTP."""
import asyncio
import shutil
import unittest
from pathlib import Path
from uuid import uuid4

import httpx

from lunar_api.loop.api.application import create_resources as create_loop_resources
from lunar_api.loop.storage.store import Store
from lunar_api.search.api.application import create_app as create_search_app
from lunar_api.search.storage.repository import Repository
from tests.search.test_agent import TestProvider as SearchProvider
from tests.search.tools_service import ensure_tools


class NoModel:
    def public(self):
        return {'configured': False, 'model': 'unused'}

    async def answer_once(self, _messages):
        raise AssertionError('Observation delivery must not run a model')


class LocalCompositionTests(unittest.IsolatedAsyncioTestCase):
    async def test_sink_commit_before_ack_reopens_idempotently_without_self_http(self):
        ensure_tools()
        root = Path(__file__).resolve().parents[1] / '.cache' / 'local-composition'
        directory = root / str(uuid4())
        provider = SearchProvider()
        repository = Repository(directory / 'search' / 'search.sqlite3')
        search_app = create_search_app(repository, provider)
        search = search_app.state.search
        loop = create_loop_resources(directory / 'loop', ai=NoModel(), search_runtime=search)
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=search_app),
                base_url='http://127.0.0.1:4321',
                headers={'Origin': 'http://127.0.0.1:5000'},
            ) as client:
                response = await client.post('/api/legal/search', json={'taskId': 'ny-delivery'})
            self.assertEqual(response.status_code, 200, response.text)
            result = response.json()
            self.assertEqual(len(repository.pending()), 1)
            attempted = asyncio.Event()

            async def committed_but_no_ack(value):
                await loop.record_legal(value)
                attempted.set()
                raise OSError('controlled lost acknowledgement')

            search.event_sink = committed_but_no_ack
            async with search.lifespan():
                await asyncio.wait_for(attempted.wait(), 3)
            self.assertEqual(len(repository.pending()), 1)
            review_id = loop.reviews.for_request(result['id'])['id']
            self.assertEqual(len(loop.reviews.listing()), 1)

            reopened = create_search_app(Repository(repository.path), provider).state.search
            restored = create_loop_resources(
                directory / 'loop', store=Store(directory / 'loop'),
                ai=NoModel(), search_runtime=reopened,
            )
            delivered = asyncio.Event()

            async def receive(value):
                await restored.record_legal(value)
                delivered.set()

            reopened.event_sink = receive
            async with reopened.lifespan():
                await asyncio.wait_for(delivered.wait(), 3)
            self.assertEqual(reopened.repository.pending(), [])
            self.assertEqual(len(restored.reviews.listing()), 1)
            self.assertEqual(restored.reviews.for_request(result['id'])['id'], review_id)
            self.assertEqual(len(restored.executions.listing()), 1)
            self.assertEqual(len(provider.calls), 1)
            self.assertEqual(restored.legal.client.url, 'in-process:search')
            self.assertEqual(restored.experiments.client.url, 'in-process:studio')
        finally:
            self.assertEqual(directory.resolve().parent, root.resolve())
            shutil.rmtree(directory)
