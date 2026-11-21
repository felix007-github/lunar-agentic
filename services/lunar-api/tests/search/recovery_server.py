"""Hard-restart browser fixture with durable call counts and no external model."""

import asyncio
import json
import os
from pathlib import Path

import uvicorn

from lunar_api.search.api import create_app
from lunar_api.search.storage.repository import Repository
from tests.search.test_agent import TestProvider


class RecoveryProvider(TestProvider):
    def __init__(self, directory):
        super().__init__()
        self.directory = directory

    async def complete(self, messages):
        routing = messages[0]['content'].startswith('你是法律资料搜索 Agent 的意图路由器')
        with (self.directory / 'calls.jsonl').open('a', encoding='utf-8') as stream:
            stream.write(json.dumps({'kind': 'understand' if routing else 'summary'}) + '\n')
        if not routing and not (self.directory / 'allow-summary').exists():
            (self.directory / 'summary-ready').write_text('waiting', encoding='utf-8')
            await asyncio.Event().wait()
        return await super().complete(messages)

    async def stream(self, messages):
        routing = messages[0]['content'].startswith('你是法律资料搜索 Agent 的意图路由器')
        if not routing and not (self.directory / 'allow-summary').exists():
            yield '{"conclusion":"重启前的临时预览'
        raw = await self.complete(messages)
        for index in range(0, len(raw), 3):
            yield raw[index:index + 3]
            await asyncio.sleep(.01)


if __name__ == '__main__':
    root = Path(__file__).resolve().parents[1] / '.cache' / 'browser'
    directory = Path(os.environ['AGENT_TEST_DIRECTORY']).resolve()
    if directory.parent != root.resolve():
        raise RuntimeError('Invalid test directory')
    uvicorn.run(create_app(Repository(directory / 'search.sqlite3'), RecoveryProvider(directory)),
                host='127.0.0.1', port=int(os.environ['LEGAL_SEARCH_PORT']), log_level='warning')
