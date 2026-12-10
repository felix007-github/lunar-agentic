"""Isolated real API with a deterministic citation model for browser regressions."""

import asyncio
import json
import os
import re
from pathlib import Path

import uvicorn

from lunar_api.app import create_app
from lunar_api.config import Settings
from lunar_api.storage.database import PostgresDatabase
from tests.database import ensure_browser_database_url

QUOTES = [
    ("Example v. Sample, 123 Test 456 (2026)", "case"),
    ("《示例法》第十二条", "statute"),
    ("Article 14 of the Sample Act", "article"),
]


class CitationModel:
    def __init__(self):
        self.calls = 0

    def public(self):
        return {"configured": True}

    async def complete(self, messages):
        self.calls += 1
        await asyncio.sleep(0.3)
        candidates = []
        for block in json.loads(messages[-1]["content"])["blocks"]:
            for quote, kind in QUOTES:
                for occurrence in range(block["text"].count(quote)):
                    candidates.append(
                        {
                            "blockId": block["id"],
                            "quote": quote,
                            "kind": kind,
                            "occurrence": occurrence,
                        }
                    )
        return json.dumps({"citations": candidates}, ensure_ascii=False)


if __name__ == "__main__":
    ensure_browser_database_url()
    prefix = os.environ["CITATION_TEST_SCHEMA"]
    if not re.fullmatch(r"test_case_[a-f0-9]{20,32}", prefix):
        raise ValueError("An isolated browser schema prefix is required")
    database = PostgresDatabase(os.environ["TEST_DATABASE_URL"], prefix)
    port = int(os.environ["CITATION_TEST_API_PORT"])
    model = CitationModel()
    app = create_app(
        Settings(
            data_dir=Path(os.environ["CITATION_TEST_DATA"]),
            port=port,
            frontend_port=int(os.environ["CITATION_TEST_WEB_PORT"]),
            environ={},
            env_file=None,
        ),
        overrides={"citation_provider": model, "database": database},
    )

    @app.get("/_test/citation-model")
    def count():
        return {"calls": model.calls}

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
