import copy
import json
import shutil
import sqlite3
import unittest
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from lunar_api.loop.storage.store import Store, conversation


class SQLiteStoreTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(__file__).resolve().parents[1] / ".cache" / "tests"
        self.directory = self.root / str(uuid4())
        self.directory.mkdir(parents=True)

    def tearDown(self):
        self.assertEqual(self.directory.resolve().parent, self.root.resolve())
        shutil.rmtree(self.directory)

    def sample(self):
        chat = conversation()
        chat["messages"] = [
            {"id": "u", "role": "user", "content": "解释 RAG", "status": "complete"},
            {"id": "a", "role": "assistant", "content": "模型回答", "status": "complete",
             "memoryIds": ["m"], "trace": {"messages": [{"role": "user", "content": "解释 RAG"}]}},
        ]
        return {"conversations": [chat], "version": 3,
                "memories": [{"id": "m", "conversationId": chat["id"], "title": "简短解释",
                              "lesson": "先给结论。", "type": "preference", "scope": "global",
                              "active": True, "tags": ["解释"], "rationale": "用户要求。",
                              "createdAt": "2026-11-05T00:00:00Z", "sourceProposalId": "p"}],
                "proposals": [{"id": "p", "conversationId": chat["id"], "messageId": "a",
                               "feedback": "简短一些", "activated": True,
                               "judgment": {"before": 3, "after": 9, "passed": True}}]}

    def test_legacy_migration_preserves_content_and_runs_only_once(self):
        original = self.sample()
        legacy = self.directory / "chat-state.json"
        legacy.write_text(json.dumps(original, ensure_ascii=False), encoding="utf-8-sig")
        store = Store(self.directory)
        self.assertEqual(store.state, original)
        self.assertEqual(store.path.name, "chat-state.sqlite3")
        with closing(sqlite3.connect(store.path)) as connection, connection:
            self.assertEqual(connection.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(connection.execute("SELECT content FROM messages WHERE id='u'").fetchone()[0], "解释 RAG")
            self.assertEqual(connection.execute("SELECT count(*) FROM messages").fetchone()[0], 2)
            self.assertEqual(connection.execute("SELECT value FROM metadata WHERE key='legacy_json_imported'").fetchone()[0], "1")
        store.state["memories"] = []
        store.state["proposals"] = []
        store.state["conversations"][0]["messages"] = []
        store.save()
        # Stale legacy data must not resurrect anything removed from SQLite.
        self.assertEqual(Store(self.directory).state, store.state)
        self.assertEqual(json.loads(legacy.read_text(encoding="utf-8-sig")), original)

    def test_save_is_atomic_when_duplicate_message_ids_fail(self):
        store = Store(self.directory)
        store.state = self.sample()
        store.save()
        saved = copy.deepcopy(store.state)
        store.state["conversations"][0]["title"] = "不应提交的标题"
        store.state["conversations"][0]["messages"].append(
            copy.deepcopy(store.state["conversations"][0]["messages"][0]))
        with self.assertRaises(ValueError):
            store.save()
        self.assertEqual(Store(self.directory).state, saved)

    def test_failed_migration_can_retry_without_partial_data(self):
        legacy = self.directory / "chat-state.json"
        original = self.sample()
        invalid = copy.deepcopy(original)
        invalid["conversations"][0]["messages"].append(copy.deepcopy(invalid["conversations"][0]["messages"][0]))
        legacy.write_text(json.dumps(invalid), encoding="utf-8")
        with self.assertRaises(ValueError):
            Store(self.directory)
        legacy.write_text(json.dumps(original), encoding="utf-8")
        self.assertEqual(Store(self.directory).state, original)

    def test_interrupted_generation_recovers_as_cancelled(self):
        original = self.sample()
        original["conversations"][0]["messages"][-1]["status"] = "streaming"
        store = Store(self.directory)
        store.state = original
        store.save()
        recovered = Store(self.directory)
        self.assertEqual(recovered.state["conversations"][0]["messages"][-1]["status"], "cancelled")
        self.assertEqual(Store(self.directory).state, recovered.state)

    def test_deleting_a_conversation_removes_its_sql_message_rows(self):
        store = Store(self.directory)
        store.state = self.sample()
        store.save()
        store.state["conversations"] = [conversation()]
        store.state["memories"] = []
        store.state["proposals"] = []
        store.save()
        with closing(sqlite3.connect(store.path)) as connection, connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM messages").fetchone()[0], 0)
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_unchanged_save_does_not_rewrite_entity_rows(self):
        store = Store(self.directory)
        store.state = self.sample()
        store.save()
        with closing(sqlite3.connect(store.path)) as connection, connection:
            connection.executescript("""
                CREATE TABLE changes (id TEXT);
                CREATE TRIGGER record_message_update AFTER UPDATE ON messages
                BEGIN INSERT INTO changes VALUES(new.id); END;
            """)
        store.save()
        with closing(sqlite3.connect(store.path)) as connection, connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM changes").fetchone()[0], 0)
