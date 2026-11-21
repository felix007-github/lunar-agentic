"""Isolated browser-test API. No model gateway or existing user database is used."""
import os
from pathlib import Path

import uvicorn

from lunar_api.loop.api.application import create_app
from lunar_api.loop.storage.store import Store
from tests.loop.test_review import NoAI


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1] / ".cache" / "review-browser"
    directory = Path(os.environ["REVIEW_TEST_DIRECTORY"]).resolve()
    if directory.parent != root.resolve():
        raise RuntimeError("Test database must stay within the browser-test cache")
    store = Store(directory)
    chat = store.state["conversations"][0]
    chat["title"] = "浏览器测试：本地聊天"
    chat["messages"] = [
        {"id": "local-user", "role": "user", "content": "解释一下记忆。", "status": "complete"},
        {"id": "local-answer", "role": "assistant", "content": "用于浏览器采集验证的本地回复。", "status": "complete", "model": "no-model-test",
         "trace": {"messages": [{"role": "user", "content": "原始模型请求快照"}], "recall": {"mode": "off"}, "memoryDecisions": [], "version": 0}}
    ]
    store.save()
    uvicorn.run(create_app(store, NoAI()), host="127.0.0.1", port=int(os.environ["BACKEND_PORT"]), log_level="warning")
