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
from lunar_api.studio.core.errors import ServiceError as StudioError
from lunar_api.studio.schemas.contracts import validate
from lunar_api.studio.services.chat.service import ChatService
from psycopg import sql

REPOSITORY = Path(__file__).resolve().parents[3]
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

    def __init__(self, mode, directory):
        self.mode, self.directory = mode, directory

    def public(self):
        return {
            "configured": True,
            "model": "browser-test-business-model",
            "host": "local-test",
            "provider": "test",
        }

    async def complete(self, messages):
        data = json.loads(messages[-1]["content"])
        routing = messages[0]["content"].startswith(
            "你是法律资料搜索 Agent 的意图路由器"
        )
        if self.mode == "recovery":
            with (self.directory / "calls.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(
                    json.dumps({"kind": "understand" if routing else "summary"}) + "\n"
                )
            if not routing and not (self.directory / "allow-summary").exists():
                (self.directory / "summary-ready").write_text(
                    "waiting", encoding="utf-8"
                )
                await asyncio.Event().wait()
        if routing:
            message = data["message"]
            context = (
                "\n".join(
                    item["content"]
                    for item in data["history"]
                    if item["role"] == "user"
                )
                + "\n"
                + message
            )
            if message.strip() in ("你好", "您好"):
                return json.dumps(
                    {
                        "mode": "reply",
                        "content": "你好，可以直接告诉我需要检索什么资料。",
                    },
                    ensure_ascii=False,
                )
            matches = re.findall("纽约州|新泽西州|加州|马萨诸塞州", context)
            if not matches:
                return json.dumps(
                    {"mode": "reply", "content": "你希望检索哪个地区的资料？"},
                    ensure_ascii=False,
                )
            years = re.findall(r"20\d{2}", context)
            return json.dumps(
                {
                    "mode": "search",
                    "jurisdiction": matches[-1],
                    "yearFrom": int(years[-1]) if years else 0,
                    "topic": "合同 付款" if "付款" in context else "合同 交付",
                },
                ensure_ascii=False,
            )
        return json.dumps(
            {
                "conclusion": "根据实际取回的合成资料整理如下。",
                "points": [
                    {"text": item["text"], "citationIds": [item["id"]]}
                    for item in data["documents"]
                ],
                "limitations": "仅合成资料，未连接真实法律数据库。",
            },
            ensure_ascii=False,
        )

    async def stream(self, messages):
        routing = messages[0]["content"].startswith(
            "你是法律资料搜索 Agent 的意图路由器"
        )
        if (
            self.mode == "stream"
            and json.loads(messages[-1]["content"]).get("message") == "流式错误"
        ):
            yield '{"mode":"reply","content":"这段尚未校验'
            await asyncio.sleep(0.2)
            raise SearchError(502, "测试连接中断")
        if (
            self.mode == "recovery"
            and not routing
            and not (self.directory / "allow-summary").exists()
        ):
            yield '{"conclusion":"重启前的临时预览'
        raw = await self.complete(messages)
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--mode",
        choices=("studio", "search", "stream", "recovery"),
    )
    parser.add_argument("--origin", type=local_url)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--cleanup", action="store_true")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--tools-url", type=local_url, default="http://127.0.0.1:1/mcp")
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
    overrides = {
        "search_provider": SearchModel(args.mode, directory),
    }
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
            tools_mcp_url=args.tools_url,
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
