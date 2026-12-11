"""Isolated Assistant API with controlled attachment answers for browser regressions."""

import json
import os
import re
from pathlib import Path

import uvicorn

from lunar_api.app import create_app
from lunar_api.config import Settings
from lunar_api.storage.database import PostgresDatabase
from tests.database import ensure_browser_database_url

PAYMENT = "项目分两个阶段交付，第二阶段验收后支付尾款。"


class AttachmentModel:
    endpoint = "https://test.invalid"

    def public(self):
        return {"configured": True, "model": "attachment-test-model"}

    async def complete(self, messages):
        request = json.loads(messages[-1]["content"])
        if "message" in request:
            return json.dumps({"mode": "document"})
        source = re.search(r"\[(b\d+)\] " + re.escape(PAYMENT), request["document"])
        if source is None:
            return json.dumps({"content": "附件中未找到付款约定。", "blockIds": []})
        return json.dumps({"content": PAYMENT, "blockIds": [source[1]]}, ensure_ascii=False)


if __name__ == "__main__":
    ensure_browser_database_url()
    prefix = os.environ["CITATION_TEST_SCHEMA"]
    if not re.fullmatch(r"test_case_[a-f0-9]{20,32}", prefix):
        raise ValueError("An isolated browser schema prefix is required")
    database = PostgresDatabase(os.environ["TEST_DATABASE_URL"], prefix)
    port = int(os.environ["CITATION_TEST_API_PORT"])
    app = create_app(
        Settings(
            data_dir=Path(os.environ["CITATION_TEST_DATA"]),
            port=port,
            frontend_port=int(os.environ["CITATION_TEST_WEB_PORT"]),
            environ={},
            env_file=None,
        ),
        overrides={"search_provider": AttachmentModel(), "database": database},
    )

    try:
        uvicorn.run(
            app,
            host="127.0.0.1",
            port=port,
            log_level="warning",
            loop="lunar_api.common.event_loop:selector_loop_factory",
        )
    finally:
        database.close()
