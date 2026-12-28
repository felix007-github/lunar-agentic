import json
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


def _index_fallback_metadata(result):
    retrieval = result.get("retrieval")
    if not isinstance(retrieval, dict) or retrieval.get("mode") != "lexical":
        return {}
    reason = retrieval.get("vectorFallbackReason", retrieval.get("fallbackReason"))
    if reason in ("vector-index-pending", "vector-index-deferred"):
        return {"retrieval": {"mode": "lexical", "fallbackReason": reason}}
    return {}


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
        return json.loads(row[0])

    def conversation(self,identifier,*,connection=None):
        if connection is not None:return self._conversation(connection,identifier)
        with closing(self.connect()) as db:return self._conversation(db,identifier)

    def conversations(self):
        with closing(self.connect()) as db:
            result=[]
            for row in db.execute('SELECT data FROM conversations ORDER BY updated_at DESC,id'):
                chat=json.loads(row[0]);result.append({k:chat[k] for k in ('id','title','createdAt','updatedAt')}|{'messageCount':len(chat['messages']),'requestIds':[m['requestId'] for m in chat['messages'] if m.get('requestId')]})
            return result

    def create_conversation(self):
        from uuid import uuid4
        chat={'id':str(uuid4()),'title':'新的对话','createdAt':now(),'updatedAt':now(),'messages':[]}
        with closing(self.connect()) as db,db:
            db.begin_write()
            db.execute('INSERT INTO conversations VALUES (?,?,?,?)',(chat['id'],chat['createdAt'],chat['updatedAt'],encode(chat)))
        return chat

    def rename_conversation(self, identifier, title):
        with closing(self.connect()) as db, db:
            db.begin_write()
            chat = self._conversation(db, identifier)
            chat.update(title=title, titleEdited=True, updatedAt=now())
            db.execute('UPDATE conversations SET updated_at=?,data=? WHERE id=?',
                       (chat['updatedAt'], encode(chat), identifier))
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
                chat = {'id': str(uuid4()), 'title': '新的对话', 'createdAt': now(), 'updatedAt': now(), 'messages': []}
                db.execute('INSERT INTO conversations VALUES (?,?,?,?)', (chat['id'], chat['createdAt'], chat['updatedAt'], encode(chat)))
            if any(m.get('citationDocumentId') == document_id for m in chat['messages']):
                return chat
            if any(m.get('status') == 'pending' and m.get('requestId') for m in chat['messages']):
                raise ServiceError(409, '请等待当前回复完成后再上传 HTML。')
            common = {'citationDocumentId': document_id, 'citationFilename': filename, 'status': 'complete', 'createdAt': now()}
            chat['messages'].extend([
                {**common, 'id': 'citation-upload:' + document_id, 'role': 'user', 'kind': 'citation_upload',
                 'content': instruction or '已上传 HTML 附件。'},
                {**common, 'id': 'citation-task:' + document_id, 'role': 'assistant', 'kind': 'citation_task',
                 'content': '已收到 HTML，可围绕这份附件提问。'},
            ])
            if chat['title'] == '新的对话' and not chat.get('titleEdited'):
                chat['title'] = filename[:48]
            chat['updatedAt'] = now()
            db.execute('UPDATE conversations SET updated_at=?,data=? WHERE id=?', (chat['updatedAt'], encode(chat), chat['id']))
            return chat

    def cached_turn(self,chat_id,message,request_id,*,attachment_id=None,clarification_request_id=None,library_item_id=None):
        """Read an existing idempotent result without starting a new turn."""
        with closing(self.connect()) as db:
            chat=self._conversation(db,chat_id)
            old=db.execute('SELECT conversation_id,status FROM chat_turns WHERE id=?',(request_id,)).fetchone()
            if old:
                user=next((m for m in chat['messages'] if m.get('id')=='user:'+request_id),None)
                if (old[0]!=chat_id or not user or user['content']!=message or user.get('attachmentId')!=attachment_id
                        or user.get('clarificationRequestId')!=clarification_request_id
                        or user.get('libraryItemId')!=library_item_id):
                    raise ServiceError(409,'请求编号已用于其他消息。')
                if old[1]=='complete':return chat,json.loads(db.execute('SELECT data FROM executions WHERE id=?',(request_id,)).fetchone()[0])
                raise ServiceError(409,'这条消息正在处理或已失败，请查看会话后再发送新消息。')
            if db.execute('SELECT 1 FROM executions WHERE id=?',(request_id,)).fetchone():raise ServiceError(409,'请求编号已用于另一条业务记录。')
            return None

    def fail_cancelled_turn(self, chat_id, request_id):
        """Close a cancelled initial reservation that never reached the agent body."""
        with self.transaction() as db:
            turn = db.execute('SELECT conversation_id,status FROM chat_turns WHERE id=?', (request_id,)).fetchone()
            if turn != (chat_id, 'pending'):
                return
            chat = self._conversation(db, chat_id)
            answer = next((item for item in chat['messages'] if item.get('id') == 'assistant:' + request_id), None)
            if answer is None:
                return
            answer.update(status='failed', content='连接已断开，本轮回复尚未开始，请重新发送消息。')
            chat['updatedAt'] = now()
            db.execute('UPDATE conversations SET updated_at=?,data=? WHERE id=?', (chat['updatedAt'], encode(chat), chat_id))
            db.execute("UPDATE chat_turns SET status='failed' WHERE id=?", (request_id,))
        search_event('request.finished', request_id, chat_id, status='cancelled', errorCode='request-cancelled')

    def begin_turn(self,chat_id,message,request_id,*,attachment_id=None,clarification_request_id=None,library_item_id=None):
        with closing(self.connect()) as db,db:
            db.begin_write();chat=self._conversation(db,chat_id)
            old=db.execute('SELECT conversation_id,status FROM chat_turns WHERE id=?',(request_id,)).fetchone()
            if old:
                user=next((m for m in chat['messages'] if m.get('id')=='user:'+request_id),None)
                if (old[0]!=chat_id or not user or user['content']!=message or user.get('attachmentId')!=attachment_id
                        or user.get('clarificationRequestId')!=clarification_request_id
                        or user.get('libraryItemId')!=library_item_id):
                    raise ServiceError(409,'请求编号已用于其他消息。')
                if old[1]=='complete':return chat,json.loads(db.execute('SELECT data FROM executions WHERE id=?',(request_id,)).fetchone()[0])
                raise ServiceError(409,'这条消息正在处理或已失败，请查看会话后再发送新消息。')
            if db.execute('SELECT 1 FROM executions WHERE id=?',(request_id,)).fetchone():raise ServiceError(409,'请求编号已用于另一条业务记录。')
            if clarification_request_id:
                last=chat['messages'][-1] if chat['messages'] else {}
                if (last.get('requestId')!=clarification_request_id or last.get('status')!='complete'
                        or not (last.get('materialClarification') or last.get('attachmentClarification'))):
                    raise ServiceError(409,'这组选项已失效，请从最新回复中选择资料。')
            user={'id':'user:'+request_id,'role':'user','content':message,'status':'complete','createdAt':now()}
            if attachment_id:
                user['attachmentId']=attachment_id
            if clarification_request_id:
                user['clarificationRequestId']=clarification_request_id
            if library_item_id:
                user['libraryItemId']=library_item_id
            chat['messages'].extend([user,
                                     {'id':'assistant:'+request_id,'role':'assistant','content':'','status':'pending','createdAt':now(),'requestId':request_id}])
            if chat['title']=='新的对话' and not chat.get('titleEdited'):chat['title']=message[:32]
            chat['updatedAt']=now();db.execute('UPDATE conversations SET updated_at=?,data=? WHERE id=?',(chat['updatedAt'],encode(chat),chat_id))
            db.execute("INSERT INTO chat_turns VALUES (?,?,'pending')",(request_id,chat_id))
        search_event('request.started', request_id, chat_id, status='running', documentId=attachment_id)
        return chat,None

    def finish_turn(self,chat_id,result,failed=False,*,memory=None):
        status = 'failed' if failed else 'complete'
        log_status = 'cancelled' if failed and result.get('cancelled') is True else 'failed' if failed else 'completed'
        # Keep the existing public-result normalization, including callers that
        # retained the original object and callers that reloaded it after restart.
        result['executionKind'] = 'public'
        with closing(self.connect()) as db,db:
            db.begin_write();chat=self._conversation(db,chat_id)
            turn = db.execute('SELECT conversation_id,status FROM chat_turns WHERE id=?', (result['id'],)).fetchone()
            if not turn or turn[0] != chat_id or result.get('conversationId', chat_id) != chat_id:
                raise ServiceError(409, '请求编号与当前会话不一致。')
            old = db.execute('SELECT data FROM executions WHERE id=?', (result['id'],)).fetchone()
            if old:
                same = json.dumps(json.loads(old[0]), sort_keys=True, ensure_ascii=False, allow_nan=False) == json.dumps(result, sort_keys=True, ensure_ascii=False, allow_nan=False)
                if turn[1] == status and same:
                    return chat
                raise ServiceError(409, '请求已有终结结果，不能覆盖或改变状态。')
            if turn[1] != 'pending':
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
            chat['updatedAt']=now();db.execute('UPDATE conversations SET updated_at=?,data=? WHERE id=?',(chat['updatedAt'],encode(chat),chat_id))
            db.execute('UPDATE chat_turns SET status=? WHERE id=?',(status,result['id']))
            self._save_execution(db,result,'public')
        log_result(result, conversation_id=chat_id, status=log_status)
        return chat

    def for_request(self,identifier):
        with closing(self.connect()) as db:
            row=db.execute('SELECT conversation_id FROM chat_turns WHERE id=?',(identifier,)).fetchone()
            if not row:raise ServiceError(404,'此请求没有对应会话。')
            return self._conversation(db,row[0])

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
                    chat['updatedAt'] = now()
                    db.execute(
                        'UPDATE conversations SET updated_at=?,data=? WHERE id=?',
                        (chat['updatedAt'], encode(chat), cid),
                    )
                db.execute("UPDATE chat_turns SET status='failed' WHERE id=?", (request_id,))
                interrupted.append((request_id, cid))
        for request_id, cid in interrupted:
            search_event('request.finished', request_id, cid, status='interrupted',
                         errorCode='service-restarted')
