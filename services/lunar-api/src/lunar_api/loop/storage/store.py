"""SQLite persistence. The demo keeps one in-process state cache and uses one worker."""
import asyncio
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def conversation(matter_id=None):
    chat = {"id": str(uuid4()), "title": "新的对话", "createdAt": now(), "messages": []}
    if matter_id:
        chat["matterId"] = matter_id
    return chat


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def metadata(value, excluded):
    return encode({key: item for key, item in value.items() if key not in excluded})


class Store:
    def __init__(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / "chat-state.sqlite3"
        self.lock = asyncio.Lock()
        with closing(self.connect()) as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version > 1:
                raise RuntimeError("数据库版本高于当前程序支持的版本。")
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, created_at TEXT NOT NULL,
                    position INTEGER NOT NULL, metadata_json TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                    position INTEGER NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL,
                    metadata_json TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS messages_conversation ON messages(conversation_id, position);
                CREATE TABLE IF NOT EXISTS memories (
                    id TEXT PRIMARY KEY, conversation_id TEXT, position INTEGER NOT NULL,
                    title TEXT NOT NULL, lesson TEXT NOT NULL, type TEXT NOT NULL,
                    scope TEXT NOT NULL, active INTEGER NOT NULL CHECK(active IN (0,1)),
                    metadata_json TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS memories_scope ON memories(scope, conversation_id, active);
                CREATE TABLE IF NOT EXISTS proposals (
                    id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL,
                    position INTEGER NOT NULL, metadata_json TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS proposals_conversation ON proposals(conversation_id);
            """)
            # The marker and imported rows commit together, so an interrupted migration can retry.
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                initialized = connection.execute("SELECT value FROM metadata WHERE key='initialized'").fetchone()
                if initialized is None:
                    legacy = directory / "chat-state.json"
                    self.state = (json.loads(legacy.read_text(encoding="utf-8-sig")) if legacy.exists()
                                  else {"conversations": [conversation()], "memories": [], "proposals": [], "version": 0})
                    self.write(connection)
                    connection.execute("INSERT INTO metadata VALUES ('initialized', '1')")
                    connection.execute("INSERT INTO metadata VALUES ('legacy_json_imported', ?)", (str(int(legacy.exists())),))
                connection.execute("PRAGMA user_version=1")
            self.state = self.read(connection)
        interrupted = False
        for chat in self.state["conversations"]:
            for message in chat["messages"]:
                if message.get("status") == "streaming":
                    message.update(status="cancelled", error="服务重启中断了生成，请重新提问。")
                    interrupted = True
        if interrupted:
            self.save()

    def connect(self):
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    @staticmethod
    def sync(connection, table, columns, rows):
        # Table/column identifiers are fixed by this module, never supplied by callers.
        identifiers = [row[0] for row in rows]
        if len(set(identifiers)) != len(identifiers):
            raise ValueError(f"{table} 中存在重复 ID，已取消保存。")
        existing = {row[0] for row in connection.execute(f"SELECT id FROM {table}")}
        removed = existing - set(identifiers)
        connection.executemany(f"DELETE FROM {table} WHERE id=?", ((key,) for key in removed))
        assignments = ",".join(f"{column}=excluded.{column}" for column in columns[1:])
        changed = " OR ".join(f"{table}.{column} IS NOT excluded.{column}" for column in columns[1:])
        sql = (f"INSERT INTO {table} ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)}) "
               f"ON CONFLICT(id) DO UPDATE SET {assignments} WHERE {changed}")
        connection.executemany(sql, rows)

    def write(self, connection):
        state = self.state
        if set(state) != {"conversations", "memories", "proposals", "version"}:
            raise ValueError("存储数据字段不受支持，已取消保存。")
        chats, messages, memories, proposals = [], [], [], []
        for index, chat in enumerate(state["conversations"]):
            chats.append((chat["id"], chat["title"], chat["createdAt"], index,
                          metadata(chat, {"id", "title", "createdAt", "messages"})))
            for position, message in enumerate(chat["messages"]):
                messages.append((message["id"], chat["id"], position, message["role"], message["content"],
                                 metadata(message, {"id", "role", "content"})))
        for index, memory in enumerate(state["memories"]):
            memories.append((memory["id"], memory.get("conversationId"), index, memory["title"],
                             memory["lesson"], memory["type"], memory["scope"], int(memory["active"]),
                             metadata(memory, {"id", "conversationId", "title", "lesson", "type", "scope", "active"})))
        for index, proposal in enumerate(state["proposals"]):
            proposals.append((proposal["id"], proposal["conversationId"], index,
                              metadata(proposal, {"id", "conversationId"})))
        self.sync(connection, "conversations", ("id", "title", "created_at", "position", "metadata_json"), chats)
        self.sync(connection, "messages", ("id", "conversation_id", "position", "role", "content", "metadata_json"), messages)
        self.sync(connection, "memories", ("id", "conversation_id", "position", "title", "lesson", "type", "scope", "active", "metadata_json"), memories)
        self.sync(connection, "proposals", ("id", "conversation_id", "position", "metadata_json"), proposals)
        connection.execute("INSERT INTO metadata(key,value) VALUES('memory_version',?) "
                           "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(state["version"]),))

    @staticmethod
    def read(connection):
        chats = []
        by_id = {}
        for row in connection.execute("SELECT * FROM conversations ORDER BY position"):
            chat = {**json.loads(row["metadata_json"]), "id": row["id"], "title": row["title"],
                    "createdAt": row["created_at"], "messages": []}
            chats.append(chat)
            by_id[chat["id"]] = chat
        for row in connection.execute("SELECT * FROM messages ORDER BY conversation_id, position"):
            by_id[row["conversation_id"]]["messages"].append({**json.loads(row["metadata_json"]),
                "id": row["id"], "role": row["role"], "content": row["content"]})
        memories = [{**json.loads(row["metadata_json"]), "id": row["id"],
                     "conversationId": row["conversation_id"], "title": row["title"],
                     "lesson": row["lesson"], "type": row["type"], "scope": row["scope"],
                     "active": bool(row["active"])}
                    for row in connection.execute("SELECT * FROM memories ORDER BY position")]
        proposals = [{**json.loads(row["metadata_json"]), "id": row["id"], "conversationId": row["conversation_id"]}
                     for row in connection.execute("SELECT * FROM proposals ORDER BY position")]
        version = connection.execute("SELECT value FROM metadata WHERE key='memory_version'").fetchone()
        return {"conversations": chats, "memories": memories, "proposals": proposals,
                "version": int(version[0]) if version else 0}

    def save(self):
        with closing(self.connect()) as connection, connection:
            self.write(connection)

    def view(self):
        from lunar_api.loop.memory.governance import status
        from lunar_api.loop.memory.rollback import rollback_info
        from lunar_api.loop.memory.matters import MATTERS
        return {**self.state, "memories": [{**m, "governanceStatus": status(m)} for m in self.state["memories"]],
                "proposals": [{**p, "rollbackInfo": rollback_info(self.state, p)} for p in self.state["proposals"]],
                "matters": list(MATTERS), "busy": False}
