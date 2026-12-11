import copy
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from tests.applications.search import create_app
from tests.database import Repository


REPLY = "你好，可以继续提问。"


class ReplyProvider:
    endpoint = "http://test-provider"

    def __init__(self):
        self.calls = []

    def public(self):
        return {
            "configured": True,
            "model": "assistant-test-model",
            "host": "local-test",
            "provider": "test",
        }

    async def complete(self, messages):
        self.calls.append(copy.deepcopy(messages))
        return json.dumps({"mode": "reply", "content": REPLY}, ensure_ascii=False)


class AssistantChatTestCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.repository = Repository(directory / "search-store")
        self.provider = ReplyProvider()
        self.app = create_app(self.repository, self.provider)
        self.client = await self.enterAsyncContext(
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=self.app),
                base_url="http://127.0.0.1:4321",
                headers={"Origin": "http://127.0.0.1:5100"},
            )
        )
