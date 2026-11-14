"""Isolated browser fixture: paced model chunks, no external AI calls."""
import asyncio
import json
import os
from pathlib import Path

import uvicorn
from legal_search.api import create_app
from legal_search.core.protocol import ServiceError
from legal_search.storage.repository import Repository
from tests.test_agent import TestProvider


class StreamProvider(TestProvider):
    async def stream(self,messages):
        data=json.loads(messages[-1]['content'])
        if data.get('message')=='流式错误':
            yield '{"mode":"reply","content":"这段尚未校验'
            await asyncio.sleep(.2)
            raise ServiceError(502,'测试连接中断')
        raw=await self.complete(messages)
        for index in range(0,len(raw),3):
            yield raw[index:index+3]
            await asyncio.sleep(.015)


if __name__=='__main__':
    root=Path(__file__).resolve().parents[1]/'.cache'/'browser'
    directory=Path(os.environ['AGENT_TEST_DIRECTORY']).resolve()
    if directory.parent!=root.resolve():raise RuntimeError('Invalid test directory')
    uvicorn.run(create_app(Repository(directory/'search.sqlite3'),StreamProvider()),host='127.0.0.1',port=int(os.environ['LEGAL_SEARCH_PORT']),log_level='warning')
