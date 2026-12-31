import json
import re
from contextlib import closing, contextmanager
from datetime import datetime, timezone

from lunar_api.common.errors import ServiceError
from lunar_api.storage.database import DBConnection, PostgresDatabase
from lunar_api.storage.migrations import apply_migrations, register
from lunar_api.repositories.search.execution_log import log_result, search_event


def now():return datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')
def encode(v):return json.dumps(v,ensure_ascii=False,separators=(',',':'),allow_nan=False)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS executions(id TEXT PRIMARY KEY,created_at TEXT NOT NULL,kind TEXT NOT NULL,data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS conversations(id TEXT PRIMARY KEY,created_at TEXT NOT NULL,updated_at TEXT NOT NULL,data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS chat_turns(id TEXT PRIMARY KEY,conversation_id TEXT NOT NULL,status TEXT NOT NULL);
"""


def _decode_conversation(data: str) -> dict:
    chat = json.loads(data)
    chat.setdefault("revision", 0)
    return chat


def _save_conversation(db: DBConnection, chat: dict, *, update_timestamp: bool = True) -> None:
    # The revision includes changes that leave the sidebar's sort order alone.
    chat["revision"] += 1
    if update_timestamp:
        chat["updatedAt"] = now()
        db.execute(
            "UPDATE conversations SET updated_at=?,data=? WHERE id=?",
            (chat["updatedAt"], encode(chat), chat["id"]),
        )
    else:
        db.execute("UPDATE conversations SET data=? WHERE id=?", (encode(chat), chat["id"]))


def _index_fallback_metadata(result):
    retrieval = result.get("retrieval")
    if not isinstance(retrieval, dict):
        return {}
    mode = retrieval.get("mode")
    partial = mode == "hybrid" and retrieval.get("vectorCoverage") == "partial"
    if mode != "lexical" and not partial:
        return {}
    reason = retrieval.get("vectorFallbackReason", retrieval.get("fallbackReason"))
    if reason not in ("vector-index-pending", "vector-index-deferred"):
        return {}
    metadata = {"mode": mode, "fallbackReason": reason}
    if partial:
        metadata["vectorCoverage"] = "partial"
    return {"retrieval": metadata}


def _restore_library_scope(chat):
    if "libraryItemId" in chat:
        return chat
    # Before scopes were saved on the conversation, only individual questions
    # carried the selection. A later unscoped question wins over older selections.
    for message in reversed(chat["messages"]):
        message_id = message.get("id")
        if message.get("role") == "user" and isinstance(message_id, str) and message_id.startswith("user:"):
            identifier = message.get("libraryItemId")
            if isinstance(identifier, str) and re.fullmatch(r"[0-9a-f]{12}", identifier):
                return {**chat, "libraryItemId": identifier}
            break
    return chat


def _migrate_execution_history(db: DBConnection) -> None:
    """Preserve old request links for replies saved before conversations existed."""
    last_id = None
    while True:
        rows = db.execute(
            """
            SELECT e.id, e.created_at, e.data
            FROM executions AS e
            WHERE e.kind = 'public'
              AND (?::text IS NULL OR e.id > ?)
              AND NOT EXISTS (SELECT 1 FROM chat_turns AS t WHERE t.id = e.id)
            ORDER BY e.id
            LIMIT 128
            """,
            (last_id, last_id),
        ).fetchall()
        if not rows:
            return

        conversations = []
        turns = []
        for request_id, created_at, raw in rows:
            execution = json.loads(raw)
            question = execution["task"]["question"]
            conversation_id = "history:" + request_id
            chat = {
                "id": conversation_id,
                "title": question[:32],
                "createdAt": created_at,
                "updatedAt": created_at,
                "messages": [
                    {
                        "id": "user:" + request_id,
                        "role": "user",
                        "content": question,
                        "status": "complete",
                        "createdAt": created_at,
                    },
                    {
                        "id": "assistant:" + request_id,
                        "role": "assistant",
                        "content": execution["text"],
                        "status": "complete",
                        "createdAt": created_at,
                        "requestId": request_id,
                        "summary": execution["summary"],
                        "sources": execution["sources"],
                        "kind": execution.get("kind", "search"),
                        **_index_fallback_metadata(execution),
                    },
                ],
            }
            conversations.append((conversation_id, created_at, created_at, encode(chat)))
            turns.append((request_id, conversation_id))

        db.executemany(
            "INSERT INTO conversations (id,created_at,updated_at,data) VALUES (?,?,?,?) "
            "ON CONFLICT (id) DO NOTHING",
            conversations,
        )
        db.executemany(
            "INSERT INTO chat_turns (id,conversation_id,status) VALUES (?,?,'complete') "
            "ON CONFLICT (id) DO NOTHING",
            turns,
        )
        last_id = rows[-1][0]


register("search", 1, _SCHEMA)
register("search", 2, _migrate_execution_history)
register("search", 3, "ALTER TABLE chat_turns ADD COLUMN browser_metrics_recorded BOOLEAN NOT NULL DEFAULT FALSE;")


class Repository:
    def __init__(self, database: PostgresDatabase):
        self.database=database
        apply_migrations(database, "search")
    def connect(self):
        return self.database.connect("search")

    @contextmanager
    def transaction(self, connection=None):
        if connection is not None:
            yield connection
            return
        with closing(self.connect()) as db, db:
            db.begin_write()
            yield db

    @contextmanager
    def _conversation_transaction(self, identifier):
        with closing(self.connect()) as db, db:
            db.begin_conversation_write(identifier)
            yield db

    def _save_execution(self,db,value,kind):
        value['executionKind']=kind
        db.execute('INSERT INTO executions VALUES (?,?,?,?)',(value['id'],now(),kind,encode(value)))
    def execution(self,identifier):
        with closing(self.connect()) as db:
            row=db.execute("SELECT data FROM executions WHERE id=? AND kind='public'",(identifier,)).fetchone()
            if not row:raise ServiceError(404,'业务搜索记录不存在。')
            return json.loads(row[0])
    def _conversation(self,db,identifier):
        row=db.execute('SELECT data FROM conversations WHERE id=?',(identifier,)).fetchone()
        if not row:raise ServiceError(404,'会话不存在。')
        return _decode_conversation(row[0])

    def _turn_context(self, db, chat_id, request_id):
        row = db.execute(
            """
            SELECT chat.data, turn.conversation_id, turn.status, execution.data
            FROM conversations AS chat
            LEFT JOIN chat_turns AS turn ON turn.id=?
            LEFT JOIN executions AS execution ON execution.id=?
                AND (turn.id IS NULL OR turn.conversation_id=chat.id)
            WHERE chat.id=?
            """,
            (request_id, request_id, chat_id),
        ).fetchone()
        if row is None:
            raise ServiceError(404, "会话不存在。")
        chat, conversation_id, status, execution = row
        return _decode_conversation(chat), conversation_id, status, execution

    def _replay_turn(
        self, db, chat_id, message, request_id, *,
        attachment_id, clarification_request_id, library_item_id,
    ):
        chat, conversation_id, status, execution = self._turn_context(db, chat_id, request_id)
        if conversation_id is not None:
            user = next(
                (entry for entry in chat["messages"] if entry.get("id") == "user:" + request_id),
                None,
            )
            if (
                conversation_id != chat_id
                or not user
                or user["content"] != message
                or user.get("attachmentId") != attachment_id
                or user.get("clarificationRequestId") != clarification_request_id
                or user.get("libraryItemId") != library_item_id
            ):
                raise ServiceError(409, "请求编号已用于其他消息。")
            if status == "complete":
                return _restore_library_scope(chat), json.loads(execution)
            raise ServiceError(409, "这条消息正在处理或已失败，请查看会话后再发送新消息。")
        if execution is not None:
            raise ServiceError(409, "请求编号已用于另一条业务记录。")
        return chat, None

    def conversation(self,identifier,*,connection=None):
        if connection is not None:
            return _restore_library_scope(self._conversation(connection, identifier))
        with closing(self.connect()) as db:
            return _restore_library_scope(self._conversation(db, identifier))

    def conversations(self):
        with closing(self.connect()) as db:
            result=[]
            for row in db.execute('SELECT data FROM conversations ORDER BY updated_at DESC,id'):
                chat=json.loads(row[0]);result.append({k:chat[k] for k in ('id','title','createdAt','updatedAt')}|{'messageCount':len(chat['messages']),'requestIds':[m['requestId'] for m in chat['messages'] if m.get('requestId')]})
            return result

    def create_conversation(self, *, library_item_id=None):
        from uuid import uuid4
        chat = {
            "id": str(uuid4()), "title": "新的对话", "createdAt": now(), "updatedAt": now(),
            "messages": [], "revision": 0,
        }
        if library_item_id is not None:
            chat["libraryItemId"] = library_item_id
        with self._conversation_transaction(chat["id"]) as db:
            db.execute('INSERT INTO conversations VALUES (?,?,?,?)',(chat['id'],chat['createdAt'],chat['updatedAt'],encode(chat)))
        return chat

    def rename_conversation(self, identifier, title):
        with self._conversation_transaction(identifier) as db:
            chat = self._conversation(db, identifier)
            chat.update(title=title, titleEdited=True)
            _save_conversation(db, chat)
            return _restore_library_scope(chat)

    def set_library_scope(self, identifier, item_id):
        with self._conversation_transaction(identifier) as db:
            chat = self._conversation(db, identifier)
            if "libraryItemId" not in chat or chat["libraryItemId"] != item_id:
                chat["libraryItemId"] = item_id
                _save_conversation(db, chat, update_timestamp=False)
            return chat

    def delete_conversation(self, identifier, *, connection=None):
        with self.transaction(connection) as db:
            self._conversation(db, identifier)
            if db.execute(
                "SELECT 1 FROM chat_turns WHERE conversation_id=? AND status='pending'", (identifier,)
            ).fetchone():
                raise ServiceError(409, '请等待当前对话执行完成后再删除。')
            db.execute('DELETE FROM executions WHERE id IN (SELECT id FROM chat_turns WHERE conversation_id=?)', (identifier,))
            db.execute('DELETE FROM chat_turns WHERE conversation_id=?', (identifier,))
            db.execute('DELETE FROM conversations WHERE id=?', (identifier,))

    def attach_citation(self, chat_id, document_id, filename, instruction='', *, connection=None):
        """Persist an HTML attachment in chat history."""
        from uuid import uuid4
        with self.transaction(connection) as db:
            if chat_id:
                chat = self._conversation(db, chat_id)
            else:
                chat = {
                    "id": str(uuid4()), "title": "新的对话", "createdAt": now(), "updatedAt": now(),
                    "messages": [], "revision": 0,
                }
                db.execute('INSERT INTO conversations VALUES (?,?,?,?)', (chat['id'], chat['createdAt'], chat['updatedAt'], encode(chat)))
            if any(m.get('citationDocumentId') == document_id for m in chat['messages']):
                return _restore_library_scope(chat)
            if any(m.get('status') == 'pending' and m.get('requestId') for m in chat['messages']):
                raise ServiceError(409, '请等待当前回复完成后再上传 HTML。')
            if _restore_library_scope(chat).get("libraryItemId"):
                chat["libraryItemId"] = None
            common = {'citationDocumentId': document_id, 'citationFilename': filename, 'status': 'complete', 'createdAt': now()}
            chat['messages'].extend([
                {**common, 'id': 'citation-upload:' + document_id, 'role': 'user', 'kind': 'citation_upload',
                 'content': instruction or '已上传 HTML 附件。'},
                {**common, 'id': 'citation-task:' + document_id, 'role': 'assistant', 'kind': 'citation_task',
                 'content': '已收到 HTML，可围绕这份附件提问。'},
            ])
            if chat['title'] == '新的对话' and not chat.get('titleEdited'):
                chat['title'] = filename[:48]
            _save_conversation(db, chat)
            return _restore_library_scope(chat)

    def cached_turn(self,chat_id,message,request_id,*,attachment_id=None,clarification_request_id=None,library_item_id=None):
        """Read an existing idempotent result without starting a new turn."""
        with closing(self.connect()) as db:
            chat, replay = self._replay_turn(
                db, chat_id, message, request_id, attachment_id=attachment_id,
                clarification_request_id=clarification_request_id, library_item_id=library_item_id,
            )
            return (chat, replay) if replay is not None else None

    def fail_cancelled_turn(self, chat_id, request_id):
        """Close a cancelled initial reservation that never reached the agent body."""
        with self._conversation_transaction(chat_id) as db:
            turn = db.execute('SELECT conversation_id,status FROM chat_turns WHERE id=?', (request_id,)).fetchone()
            if turn != (chat_id, 'pending'):
                return
            chat = self._conversation(db, chat_id)
            answer = next((item for item in chat['messages'] if item.get('id') == 'assistant:' + request_id), None)
            if answer is None:
                return
            answer.update(status='failed', content='连接已断开，本轮回复尚未开始，请重新发送消息。')
            _save_conversation(db, chat)
            db.execute("UPDATE chat_turns SET status='failed' WHERE id=?", (request_id,))
        search_event('request.finished', request_id, chat_id, status='cancelled', errorCode='request-cancelled')

    def begin_turn(self,chat_id,message,request_id,*,attachment_id=None,clarification_request_id=None,library_item_id=None):
        with self._conversation_transaction(chat_id) as db:
            chat, replay = self._replay_turn(
                db, chat_id, message, request_id, attachment_id=attachment_id,
                clarification_request_id=clarification_request_id, library_item_id=library_item_id,
            )
            if replay is not None:
                return chat, replay
            if clarification_request_id:
                last=chat['messages'][-1] if chat['messages'] else {}
                if (last.get('requestId')!=clarification_request_id or last.get('status')!='complete'
                        or not (last.get('materialClarification') or last.get('attachmentClarification'))):
                    raise ServiceError(409,'这组选项已失效，请从最新回复中选择资料。')
            # Different conversations may race to reserve the same request ID.
            reserved = db.execute(
                "INSERT INTO chat_turns (id,conversation_id,status) VALUES (?,?,'pending') "
                "ON CONFLICT (id) DO NOTHING",
                (request_id, chat_id),
            )
            if reserved.rowcount == 0:
                raise ServiceError(409, "请求编号已用于其他消息。")
            user={'id':'user:'+request_id,'role':'user','content':message,'status':'complete','createdAt':now()}
            if attachment_id:
                user['attachmentId']=attachment_id
                if _restore_library_scope(chat).get("libraryItemId"):
                    chat["libraryItemId"] = None
            if clarification_request_id:
                user['clarificationRequestId']=clarification_request_id
            if library_item_id:
                user['libraryItemId']=library_item_id
                chat['libraryItemId']=library_item_id
            chat['messages'].extend([user,
                                     {'id':'assistant:'+request_id,'role':'assistant','content':'','status':'pending','createdAt':now(),'requestId':request_id}])
            if chat['title']=='新的对话' and not chat.get('titleEdited'):chat['title']=message[:32]
            _save_conversation(db, chat)
        search_event('request.started', request_id, chat_id, status='running', documentId=attachment_id)
        return chat,None

    def finish_turn(self,chat_id,result,failed=False,*,memory=None):
        status = 'failed' if failed else 'complete'
        log_status = 'cancelled' if failed and result.get('cancelled') is True else 'failed' if failed else 'completed'
        # Keep the existing public-result normalization, including callers that
        # retained the original object and callers that reloaded it after restart.
        result['executionKind'] = 'public'
        with self._conversation_transaction(chat_id) as db:
            chat, conversation_id, previous_status, old = self._turn_context(db, chat_id, result["id"])
            if conversation_id != chat_id or result.get('conversationId', chat_id) != chat_id:
                raise ServiceError(409, '请求编号与当前会话不一致。')
            if old is not None:
                same = json.dumps(json.loads(old), sort_keys=True, ensure_ascii=False, allow_nan=False) == json.dumps(result, sort_keys=True, ensure_ascii=False, allow_nan=False)
                if previous_status == status and same:
                    return _restore_library_scope(chat)
                raise ServiceError(409, '请求已有终结结果，不能覆盖或改变状态。')
            if previous_status != 'pending':
                raise ServiceError(409, '这条消息已结束，不能再次提交结果。')
            answer=next((m for m in chat['messages'] if m.get('id')=='assistant:'+result['id']), None)
            if answer is None:
                raise ServiceError(409, '此请求没有对应的助手消息。')
            answer.update(content=result['text'],status=status,summary=result['summary'],sources=result['sources'],kind=result.get('kind','reply'))
            if not failed:
                answer.update(_index_fallback_metadata(result))
            for key in ('materialContext','materialClarification','attachmentContext','attachmentClarification'):
                if result.get(key):
                    answer[key]=result[key]
            if not failed and memory is not None:
                chat['memory']=memory
            _save_conversation(db, chat)
            db.execute('UPDATE chat_turns SET status=? WHERE id=?',(status,result['id']))
            self._save_execution(db,result,'public')
        log_result(result, conversation_id=chat_id, status=log_status)
        return _restore_library_scope(chat)

    def for_request(self,identifier):
        with closing(self.connect()) as db:
            row=db.execute('SELECT conversation_id FROM chat_turns WHERE id=?',(identifier,)).fetchone()
            if not row:raise ServiceError(404,'此请求没有对应会话。')
            return _restore_library_scope(self._conversation(db,row[0]))

    def record_browser_metrics(self, request_id: str, first_reply_ms: int, total_ms: int) -> None:
        with closing(self.connect()) as db, db:
            row = db.execute(
                """
                UPDATE chat_turns SET browser_metrics_recorded=TRUE
                WHERE id=? AND status='complete' AND NOT browser_metrics_recorded
                RETURNING conversation_id
                """,
                (request_id,),
            ).fetchone()
            if row is None and not db.execute(
                "SELECT 1 FROM chat_turns WHERE id=? AND status='complete'", (request_id,)
            ).fetchone():
                raise ServiceError(404, "此请求没有已完成的回复。")
        if row is not None:
            search_event(
                "reply.rendered",
                request_id,
                row[0],
                firstVisibleReplyMs=first_reply_ms,
                totalMs=total_ms,
            )

    def interrupt_chat_turns(self):
        interrupted = []
        with self.transaction() as db:
            turns = db.execute(
                "SELECT id,conversation_id FROM chat_turns WHERE status='pending'"
            ).fetchall()
            for request_id, cid in turns:
                chat = self._conversation(db, cid)
                message = next(
                    (item for item in chat['messages'] if item.get('id') == 'assistant:' + request_id),
                    None,
                )
                # Close both new abandoned turns and old paused searches without touching
                # completed replies or source data.
                if message is not None:
                    message.update(status='failed', content='服务重启中断了这条回复，请重新发送消息。')
                    _save_conversation(db, chat)
                db.execute("UPDATE chat_turns SET status='failed' WHERE id=?", (request_id,))
                interrupted.append((request_id, cid))
        for request_id, cid in interrupted:
            search_event('request.finished', request_id, cid, status='interrupted',
                         errorCode='service-restarted')
