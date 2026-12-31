"""One real platform application with controlled models and isolated persistence."""

import argparse
import asyncio
import copy
import json
import os
import re
import socket
import sys
from pathlib import Path
from urllib.parse import quote, urlsplit
from uuid import uuid4

import httpx
import psycopg
import uvicorn
from lunar_api.app import create_app
from lunar_api.common.errors import ServiceError as SearchError
from lunar_api.config import Settings
from lunar_api.storage.database import PostgresDatabase
from lunar_api.common.studio.errors import ServiceError as StudioError
from lunar_api.schemas.studio.contracts import validate
from lunar_api.services.studio.chat import ChatService
from psycopg import sql

REPOSITORY = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(REPOSITORY / "services/lunar-api"))
from tests.database import ensure_browser_database_url

STATE_FILE = ".lunar-browser-postgres.json"
PREFIX = re.compile(r"test_case_[0-9a-f]{20}\Z")


def fixture_directory(path):
    absolute = path.expanduser().absolute()
    for candidate in (absolute, *absolute.parents):
        if candidate.is_symlink() or candidate.is_junction():
            raise ValueError("Browser fixture paths cannot contain links or junctions")
    directory = absolute.resolve()
    roots = (
        REPOSITORY / "frontend/.cache",
        REPOSITORY / "services/lunar-api/.cache",
        REPOSITORY / ".codex-temp",
    )
    if not any(directory.is_relative_to(root) and directory != root for root in roots):
        raise ValueError(
            "Browser persistence must use a marked, project-local temporary directory"
        )
    return directory


def fixture_state(directory, *, create=False):
    path = directory / STATE_FILE
    if not path.exists():
        if not create:
            return None
        directory.mkdir(parents=True, exist_ok=True)
        value = {
            "owner": "lunar-browser-fixture",
            "directory": str(directory),
            "schemaPrefix": "test_case_" + uuid4().hex[:20],
        }
        with path.open("x", encoding="utf-8") as stream:
            json.dump(value, stream)
    value = json.loads(path.read_text(encoding="utf-8"))
    if (
        value.get("owner") != "lunar-browser-fixture"
        or value.get("directory") != str(directory)
        or not PREFIX.fullmatch(value.get("schemaPrefix", ""))
    ):
        raise ValueError("Invalid browser fixture ownership record")
    return value


def cleanup(directory):
    state = fixture_state(directory)
    if state is None:
        return
    prefix = state["schemaPrefix"]
    ensure_browser_database_url()
    with psycopg.connect(
        os.environ["TEST_DATABASE_URL"], autocommit=True
    ) as connection:
        connection.execute("SET statement_timeout='10s'")
        users = sql.Identifier(prefix + "_auth", "users")
        exists = connection.execute(
            "SELECT to_regclass(%s)", (prefix + "_auth.users",)
        ).fetchone()[0]
        private = (
            [
                row[0]
                for row in connection.execute(
                    sql.SQL("SELECT storage_prefix FROM {}").format(users)
                )
            ]
            if exists is not None
            else []
        )
        for namespace in {prefix, *private}:
            if namespace != prefix and not re.fullmatch(
                r"user_[0-9a-f]{24}", namespace
            ):
                raise ValueError("Invalid private browser fixture namespace")
            schemas = connection.execute(
                "SELECT nspname FROM pg_namespace WHERE left(nspname,%s)=%s",
                (len(namespace) + 1, namespace + "_"),
            ).fetchall()
            for (name,) in schemas:
                connection.execute(
                    sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(name))
                )
    (directory / STATE_FILE).unlink()


def local_url(value):
    parsed = urlsplit(value)
    if (
        parsed.scheme != "http"
        or parsed.hostname != "127.0.0.1"
        or not parsed.port
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        raise argparse.ArgumentTypeError("Expected an explicit loopback HTTP endpoint")
    return value.rstrip("/")


class SearchModel:
    endpoint = "http://controlled-search-model"

    def __init__(self, mode):
        self.mode = mode

    def public(self):
        return {
            "configured": True,
            "model": "browser-test-business-model",
            "host": "local-test",
            "provider": "test",
        }

    async def complete(self, messages):
        data = json.loads(messages[-1]["content"])
        original_excerpt = "双方对软件交付是否达到验收标准有分歧。"
        revised_excerpt = "对软件交付验收结果有异议的，应在十个工作日内书面提出。"
        resolved_question = "软件交付验收中，对验收结果提出异议的期限是什么？"
        if "scopedFollowup" in data:
            followup = data["scopedFollowup"]
            turns = followup["recentTurns"]
            if followup["question"] == "那有效期多久？":
                assert [turn["question"] for turn in turns] == ["When does the warranty period begin?"]
                assert "signed acceptance form" not in messages[-1]["content"]
                return json.dumps({"question": "How long does the warranty period last?"})
            if (
                followup["question"] != "那异议期限呢？"
                or len(turns) != 1
                or not turns[0]["question"].startswith("请核对本资料的验收证据")
                or set(turns[0]) - {"question", "sections"}
                or original_excerpt in messages[-1]["content"]
            ):
                raise AssertionError("The scoped follow-up must only use the prior question and topic")
            result = {"question": resolved_question}
        elif "message" in data:
            message = data["message"]
            if "栖原软件工作室" in message:
                result = {"mode": "library_lookup", "term": "栖原软件工作室"}
            elif message in ("具体是啥纠纷啊", "那有效期多久？") and data.get("materials"):
                result = {"mode": "document"}
            elif message == "When does the warranty period begin?":
                result = {"mode": "library_qa"}
            else:
                result = {
                    "mode": "reply",
                    "content": "你好，可以直接告诉我需要检索什么资料，也可以上传 HTML 原文继续追问。",
                }
        elif "evidence" in data:
            question = data["question"]
            if question.startswith("请核对本资料的验收证据"):
                quote = original_excerpt
            elif question == resolved_question:
                quote = revised_excerpt
                if any(original_excerpt in hit["text"] for hit in data["evidence"]):
                    raise AssertionError("The scoped follow-up must exclude earlier document evidence")
            elif question == "How long does the warranty period last?":
                quote = "The warranty period lasts 24 months."
            elif question in (
                "When does the warranty period begin in the selected PDF?",
                "When does the warranty period begin?",
            ):
                quote = "The warranty period starts on the date of the signed acceptance form."
            else:
                raise AssertionError("Expected a standalone scoped question")
            hits = data["evidence"]
            hit = next(hit for hit in hits if quote in hit["text"])
            if any(other["itemId"] != hit["itemId"] for other in hits):
                raise AssertionError("The scoped query must not retrieve the same-name competitor")
            result = {
                "answer": quote,
                "support": "direct",
                "citations": [{"chunkId": hit["chunkId"], "quote": quote}],
            }
        elif block := re.search(r"^\[(b\d+)\] .*验收.*$", data.get("document", ""), re.M):
            result = {"content": "双方对软件交付是否达到验收标准有分歧。", "blockIds": [block[1]]}
        else:
            raise AssertionError("Expected an Assistant route or the matching Data Bank document")
        return json.dumps(result, ensure_ascii=False)

    async def stream(self, messages):
        question = json.loads(messages[-1]["content"]).get("message")
        if self.mode == "stream" and question == "流式错误":
            yield '{"mode":"reply","content":"这段尚未校验'
            await asyncio.sleep(0.2)
            raise SearchError(502, "测试连接中断")
        raw = await self.complete(messages)
        if self.mode == "stream" and question == "你好":
            first = raw.index("你好") + len("你好")
            yield raw[:first]
            await asyncio.sleep(0.7)
            yield raw[first:-2]
            await asyncio.sleep(0.7)
            yield raw[-2:]
            return
        for index in range(0, len(raw), 3):
            yield raw[index : index + 3]
            await asyncio.sleep(0.015 if self.mode == "stream" else 0.01)


class ControlledStudioModel:
    id = "controlled-studio-browser"

    def __init__(self, url):
        self.url = url

    async def respond(self, request, emit=None):
        async with (
            httpx.AsyncClient(timeout=60, trust_env=False) as client,
            client.stream("POST", self.url + "/provider", json=request) as response,
        ):
            response.raise_for_status()
            async for line in response.aiter_lines():
                if line.strip():
                    event = json.loads(line)
                    if event["type"] == "result":
                        return event["payload"]
                    if emit:
                        await emit(event["type"], event["payload"])
        raise RuntimeError("Controlled model stream interrupted")


class HttpFixtureChatStore:
    """Preserve isolated Studio transport fault tests; full-app E2E uses the real store."""

    def __init__(self, url):
        self.url = url

    async def call(self, document, message=None, body=None, before=None):
        path = (
            self.url
            + "/api/review-cases/"
            + quote(document, safe="")
            + "/chat-messages"
        )
        if message is not None:
            path += "/" + quote(message, safe="")
        async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
            response = await client.request(
                "GET" if body is None else "PUT",
                path,
                json=body,
                params={"before": before} if before is not None else None,
            )
        if response.status_code == 404 and message is not None and body is None:
            return None
        if response.is_error:
            raise StudioError(
                503, "chat-storage-unavailable", "聊天记录存储暂不可用，请稍后重试。"
            )
        return validate(
            "chat_page" if message is None else "chat_message",
            response.json(),
            status=502,
            code="invalid-chat-history",
        )

    async def list(self, document, before=None):
        return await self.call(document, before=before)

    async def get(self, document, message):
        return await self.call(document, message)

    async def save(self, document, message, value):
        return await self.call(document, message, copy.deepcopy(value))


class DisabledPreindex:
    """Keep risk fixture uploads inside the isolated API and its local scanner."""

    async def call(self, operation, payload, **options):
        assert operation == "search.library_preindex"
        return {"status": "disabled"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mode",
        choices=("studio", "stream", "risk"),
    )
    parser.add_argument("--origin", type=local_url)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--cleanup", action="store_true")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--provider-url", type=local_url)
    parser.add_argument("--legacy-chat", action="store_true")
    args = parser.parse_args()
    directory = fixture_directory(args.data_dir)
    if args.cleanup:
        cleanup(directory)
        return
    if not args.mode or not args.origin:
        parser.error("--mode and --origin are required when starting a fixture")
    if args.legacy_chat and not args.provider_url:
        parser.error("The controlled chat store requires --provider-url")
    state = fixture_state(directory, create=True)
    ensure_browser_database_url()
    database = PostgresDatabase(os.environ["TEST_DATABASE_URL"], state["schemaPrefix"])
    overrides = {"search_provider": SearchModel(args.mode)}
    if args.mode == "risk":
        overrides["library_preindex_client"] = DisabledPreindex()
    studio = {"AI_PROVIDER": "none", "RETRIEVAL_PROVIDER": "none"}
    if args.provider_url:
        overrides["studio_provider"] = ControlledStudioModel(args.provider_url)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", args.port))
        listener.listen(128)
        port = listener.getsockname()[1]
        settings = Settings(
            data_dir=directory,
            port=port,
            frontend_port=urlsplit(args.origin).port,
            studio_config=studio,
            search_config={},
            env_file=None,
            environ={},
        )
        try:
            app = create_app(settings, overrides={**overrides, "database": database})
            if args.legacy_chat:
                original_application_for = app.state.tenants.application_for

                async def controlled_application_for(user):
                    # Authentication and tenant selection stay real. Only this
                    # fixture's legacy transport fault double is installed afterward.
                    application = await original_application_for(user)
                    if not getattr(application.state, "controlled_chat_store", False):
                        application.state.studio.chat = ChatService(
                            HttpFixtureChatStore(args.provider_url)
                        )
                        application.state.controlled_chat_store = True
                    return application

                app.state.tenants.application_for = controlled_application_for
            print(
                json.dumps(
                    {
                        "url": f"http://127.0.0.1:{port}",
                        "pid": os.getpid(),
                        "schemaPrefix": state["schemaPrefix"],
                    }
                ),
                flush=True,
            )
            uvicorn.Server(
                uvicorn.Config(
                    app,
                    log_level="error",
                    loop="lunar_api.common.event_loop:selector_loop_factory",
                )
            ).run(sockets=[listener])
        finally:
            database.close()


if __name__ == "__main__":
    main()
