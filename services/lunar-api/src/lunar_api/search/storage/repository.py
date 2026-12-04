import json
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone

from lunar_api.common.errors import ServiceError
from lunar_api.search.services.tools import BASE_SKILL
from .execution_log import log_result, search_event


def now():return datetime.now(timezone.utc).isoformat(timespec='milliseconds').replace('+00:00','Z')
def encode(v):return json.dumps(v,ensure_ascii=False,separators=(',',':'),allow_nan=False)


class Repository:
    def __init__(self,path):
        self.path=path;path.parent.mkdir(parents=True,exist_ok=True)
        with closing(self.connect()) as db,db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS skills(id TEXT PRIMARY KEY,data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS head(id INTEGER PRIMARY KEY CHECK(id=1),skill_id TEXT NOT NULL,revision INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS executions(id TEXT PRIMARY KEY,created_at TEXT NOT NULL,kind TEXT NOT NULL,data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS conversations(id TEXT PRIMARY KEY,created_at TEXT NOT NULL,updated_at TEXT NOT NULL,data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS chat_turns(id TEXT PRIMARY KEY,conversation_id TEXT NOT NULL,status TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS chat_runs(id TEXT PRIMARY KEY,conversation_id TEXT NOT NULL,status TEXT NOT NULL,updated_at TEXT NOT NULL,data TEXT NOT NULL);
            ''')
            db.execute('INSERT OR IGNORE INTO skills VALUES (?,?)',(BASE_SKILL['id'],encode(BASE_SKILL)))
            db.execute('INSERT OR IGNORE INTO head VALUES (1,?,0)',(BASE_SKILL['id'],))
    def connect(self):return sqlite3.connect(self.path,timeout=5)

    @contextmanager
    def transaction(self, connection=None):
        if connection is not None:
            yield connection
            return
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            yield db
    def head(self):
        with closing(self.connect()) as db:
            identifier,revision=db.execute('SELECT skill_id,revision FROM head WHERE id=1').fetchone()
            return {**json.loads(db.execute('SELECT data FROM skills WHERE id=?',(identifier,)).fetchone()[0]),'revision':revision}
    def save_execution(self,value,kind):
        with closing(self.connect()) as db,db:
            self._save_execution(db,value,kind)
        if kind=='public':
            status='cancelled' if value.get('cancelled') else 'failed' if value.get('kind')=='error' else 'completed'
            log_result(value, status=status)
    def _save_execution(self,db,value,kind):
        value['executionKind']=kind
        db.execute('INSERT INTO executions VALUES (?,?,?,?)',(value['id'],now(),kind,encode(value)))
    def searches(self):
        with closing(self.connect()) as db:return [json.loads(r[0]) for r in db.execute("SELECT data FROM executions WHERE kind='public' ORDER BY created_at DESC LIMIT 5")]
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
        self.migrate_searches()
        with closing(self.connect()) as db:
            result=[]
            for row in db.execute('SELECT data FROM conversations ORDER BY updated_at DESC,id'):
                chat=json.loads(row[0]);result.append({k:chat[k] for k in ('id','title','createdAt','updatedAt')}|{'messageCount':len(chat['messages']),'requestIds':[m['requestId'] for m in chat['messages'] if m.get('requestId')]})
            return result

    def create_conversation(self):
        from uuid import uuid4
        chat={'id':str(uuid4()),'title':'新的对话','createdAt':now(),'updatedAt':now(),'messages':[]}
        with closing(self.connect()) as db,db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT COUNT(*) FROM conversations').fetchone()[0]>=100:raise ServiceError(400,'演示服务最多保存 100 个会话。')
            db.execute('INSERT INTO conversations VALUES (?,?,?,?)',(chat['id'],chat['createdAt'],chat['updatedAt'],encode(chat)))
        return chat

    def rename_conversation(self, identifier, title):
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            chat = self._conversation(db, identifier)
            chat.update(title=title, titleEdited=True, updatedAt=now())
            db.execute('UPDATE conversations SET updated_at=?,data=? WHERE id=?',
                       (chat['updatedAt'], encode(chat), identifier))
            return chat

    def delete_conversation(self, identifier, *, connection=None):
        with self.transaction(connection) as db:
            self._conversation(db, identifier)
            if db.execute("SELECT 1 FROM chat_turns t LEFT JOIN chat_runs r ON r.id=t.id "
                          "WHERE t.conversation_id=? AND t.status='pending' "
                          "AND (r.id IS NULL OR r.status!='interrupted')",
                          (identifier,)).fetchone():
                raise ServiceError(409, '请等待当前对话执行完成后再删除。')
            # Remove saved results too, otherwise legacy migration recreates the chat.
            db.execute('DELETE FROM executions WHERE id IN (SELECT id FROM chat_turns WHERE conversation_id=?)', (identifier,))
            db.execute('DELETE FROM chat_runs WHERE conversation_id=?', (identifier,))
            db.execute('DELETE FROM chat_turns WHERE conversation_id=?', (identifier,))
            db.execute('DELETE FROM conversations WHERE id=?', (identifier,))

    def attach_citation(self, chat_id, document_id, filename, instruction='', *, connection=None):
        """Persist an HTML attachment and its result in ordinary chat history."""
        from uuid import uuid4
        with self.transaction(connection) as db:
            if chat_id:
                chat = self._conversation(db, chat_id)
            else:
                if db.execute('SELECT COUNT(*) FROM conversations').fetchone()[0] >= 100:
                    raise ServiceError(400, '演示服务最多保存 100 个会话。')
                chat = {'id': str(uuid4()), 'title': '新的对话', 'createdAt': now(), 'updatedAt': now(), 'messages': []}
                db.execute('INSERT INTO conversations VALUES (?,?,?,?)', (chat['id'], chat['createdAt'], chat['updatedAt'], encode(chat)))
            if any(m.get('citationDocumentId') == document_id for m in chat['messages']):
                return chat
            if any(m.get('status') in {'pending', 'interrupted'} and m.get('requestId') for m in chat['messages']):
                raise ServiceError(409, '请先完成或继续当前搜索，再上传 HTML。')
            common = {'citationDocumentId': document_id, 'citationFilename': filename, 'status': 'complete', 'createdAt': now()}
            chat['messages'].extend([
                {**common, 'id': 'citation-upload:' + document_id, 'role': 'user', 'kind': 'citation_upload',
                 'content': instruction or '请为这份 HTML 生成引用标注。'},
                {**common, 'id': 'citation-task:' + document_id, 'role': 'assistant', 'kind': 'citation_task',
                 'content': '已收到 HTML，等待识别引用。'},
            ])
            if chat['title'] == '新的对话' and not chat.get('titleEdited'):
                chat['title'] = ('引用标注 · ' + filename)[:48]
            chat['updatedAt'] = now()
            db.execute('UPDATE conversations SET updated_at=?,data=? WHERE id=?', (chat['updatedAt'], encode(chat), chat['id']))
            return chat

    def sync_citation(self, chat_id, document_id, text, revision=None, *, connection=None):
        with self.transaction(connection) as db:
            chat = self._conversation(db, chat_id)
            message = next((m for m in chat['messages'] if m.get('id') == 'citation-task:' + document_id), None)
            if message and revision is not None and message.get('citationRevision', 0) > revision:
                return
            if message and (message['content'] != text or message.get('citationRevision') != revision):
                message['content'] = text
                if revision is not None:
                    message['citationRevision'] = revision
                chat['updatedAt'] = now()
                db.execute('UPDATE conversations SET updated_at=?,data=? WHERE id=?', (chat['updatedAt'], encode(chat), chat_id))

    def cached_turn(self,chat_id,message,request_id,*,attachment_id=None,clarification_request_id=None):
        """Read an existing idempotent result without starting a new turn."""
        with closing(self.connect()) as db:
            chat=self._conversation(db,chat_id)
            old=db.execute('SELECT conversation_id,status FROM chat_turns WHERE id=?',(request_id,)).fetchone()
            if old:
                user=next((m for m in chat['messages'] if m.get('id')=='user:'+request_id),None)
                if (old[0]!=chat_id or not user or user['content']!=message or user.get('attachmentId')!=attachment_id
                        or user.get('clarificationRequestId')!=clarification_request_id):
                    raise ServiceError(409,'请求编号已用于其他消息。')
                if old[1]=='complete':return chat,json.loads(db.execute('SELECT data FROM executions WHERE id=?',(request_id,)).fetchone()[0])
                raise ServiceError(409,'这条消息正在处理或已失败，请查看会话后再发送新消息。')
            if db.execute('SELECT 1 FROM executions WHERE id=?',(request_id,)).fetchone():raise ServiceError(409,'请求编号已用于另一条业务记录。')
            return None

    def fail_unprepared_turn(self, chat_id, request_id):
        """Close a cancelled initial reservation that never reached the agent body."""
        with self.transaction() as db:
            turn = db.execute('SELECT conversation_id,status FROM chat_turns WHERE id=?', (request_id,)).fetchone()
            if turn != (chat_id, 'pending') or db.execute('SELECT 1 FROM chat_runs WHERE id=?', (request_id,)).fetchone():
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

    def begin_turn(self,chat_id,message,request_id,*,attachment_id=None,clarification_request_id=None):
        with closing(self.connect()) as db,db:
            db.execute('BEGIN IMMEDIATE');chat=self._conversation(db,chat_id)
            old=db.execute('SELECT conversation_id,status FROM chat_turns WHERE id=?',(request_id,)).fetchone()
            if old:
                user=next((m for m in chat['messages'] if m.get('id')=='user:'+request_id),None)
                if (old[0]!=chat_id or not user or user['content']!=message or user.get('attachmentId')!=attachment_id
                        or user.get('clarificationRequestId')!=clarification_request_id):
                    raise ServiceError(409,'请求编号已用于其他消息。')
                if old[1]=='complete':return chat,json.loads(db.execute('SELECT data FROM executions WHERE id=?',(request_id,)).fetchone()[0])
                raise ServiceError(409,'这条消息正在处理或已失败，请查看会话后再发送新消息。')
            if db.execute('SELECT 1 FROM executions WHERE id=?',(request_id,)).fetchone():raise ServiceError(409,'请求编号已用于另一条业务记录。')
            if clarification_request_id:
                last=chat['messages'][-1] if chat['messages'] else {}
                if (last.get('requestId')!=clarification_request_id or last.get('status')!='complete'
                        or not last.get('attachmentClarification')):
                    raise ServiceError(409,'这组选项已失效，请从最新回复中选择文件。')
            user={'id':'user:'+request_id,'role':'user','content':message,'status':'complete','createdAt':now()}
            if attachment_id:
                user['attachmentId']=attachment_id
            if clarification_request_id:
                user['clarificationRequestId']=clarification_request_id
            chat['messages'].extend([user,
                                     {'id':'assistant:'+request_id,'role':'assistant','content':'','status':'pending','createdAt':now(),'requestId':request_id}])
            if chat['title']=='新的对话' and not chat.get('titleEdited'):chat['title']=message[:32]
            chat['updatedAt']=now();db.execute('UPDATE conversations SET updated_at=?,data=? WHERE id=?',(chat['updatedAt'],encode(chat),chat_id))
            db.execute("INSERT INTO chat_turns VALUES (?,?,'pending')",(request_id,chat_id))
        search_event('request.started', request_id, chat_id, status='running', documentId=attachment_id)
        return chat,None

    def _run(self, db, request_id):
        row = db.execute('SELECT conversation_id,status,updated_at,data FROM chat_runs WHERE id=?', (request_id,)).fetchone()
        if not row:
            raise ServiceError(404, '搜索运行记录不存在。')
        data = json.loads(row[3])
        return {'requestId': request_id, 'conversationId': row[0], 'status': row[1],
                'updatedAt': row[2], **data}

    def _update_run(self, db, run):
        data = {key: run[key] for key in ('snapshot', 'stage', 'reason') if key in run}
        db.execute('UPDATE chat_runs SET status=?,updated_at=?,data=? WHERE id=?',
                   (run['status'], run['updatedAt'], encode(data), run['requestId']))

    def run(self, request_id):
        with closing(self.connect()) as db:
            return self._run(db, request_id)

    def prepare_run(self, chat_id, request_id, snapshot):
        required = {'task', 'skill', 'history', 'trace', 'messages', 'raw', 'previousRequestId',
                    'calls', 'createdAt', 'model', 'runtimeVersion', 'suiteVersion',
                    'graphVersion', 'requestId', 'conversationId'}
        if (not isinstance(snapshot, dict) or not required.issubset(snapshot)
                or snapshot.get('requestId') != request_id or snapshot.get('conversationId') != chat_id
                or type(snapshot.get('calls')) is not int or snapshot['calls'] < 0):
            raise ServiceError(400, '搜索准备快照不完整或与当前请求不一致。')
        try:
            frozen = json.loads(encode(snapshot))
        except (TypeError, ValueError) as error:
            raise ServiceError(400, '搜索准备快照只能包含 JSON 数据。') from error
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            chat = self._conversation(db, chat_id)
            turn = db.execute('SELECT conversation_id,status FROM chat_turns WHERE id=?', (request_id,)).fetchone()
            answer = next((message for message in chat['messages'] if message.get('id') == 'assistant:' + request_id), None)
            if not turn or turn != (chat_id, 'pending') or not answer or answer.get('status') != 'pending':
                raise ServiceError(409, '只能为当前待处理消息保存搜索快照。')
            if db.execute('SELECT 1 FROM chat_runs WHERE id=?', (request_id,)).fetchone():
                existing = self._run(db, request_id)
                if existing['status'] == 'running' and existing['snapshot'] == frozen:
                    return existing
                raise ServiceError(409, '搜索准备快照已保存，不能替换原请求条件。')
            data = {'snapshot': frozen, 'stage': {'id': 'prepared', 'text': '搜索条件与执行快照已保存。'}}
            db.execute('INSERT INTO chat_runs VALUES (?,?,?,?,?)',
                       (request_id, chat_id, 'running', now(), encode(data)))
            run=self._run(db, request_id)
        search_event('run.prepared', request_id, chat_id, run_id=request_id, status='running')
        return run

    def save_run_stage(self, request_id, stage):
        if (not isinstance(stage, dict) or any(not isinstance(stage.get(key), str) or not stage[key]
                                             for key in ('id', 'text'))):
            raise ServiceError(400, '运行阶段需包含 id 和 text。')
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            run = self._run(db, request_id)
            if run['status'] != 'running':
                return False
            run.update(stage=stage, updatedAt=now())
            self._update_run(db, run)
        search_event('stage.recorded', request_id, run['conversationId'], run_id=request_id,
                     step=stage['id'], status='running')
        return True

    def record_run_call(self, request_id):
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            run = self._run(db, request_id)
            if run['status'] != 'running':
                raise ServiceError(409, '当前搜索运行未执行，不能记录模型调用。')
            run['snapshot']['calls'] += 1
            run['updatedAt'] = now()
            self._update_run(db, run)
        calls=run['snapshot']['calls']
        search_event('model.started', request_id, run['conversationId'], run_id=request_id,
                     step='compose_summary', status='running', modelCalls=calls)
        return calls

    def claim_run(self, request_id, model, runtime_version, suite_version, graph_version):
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            run = self._run(db, request_id)
            if run['status'] != 'interrupted':
                raise ServiceError(409, '只有服务中断的搜索可以继续执行。')
            snapshot = run['snapshot']
            expected = {'model': model, 'runtimeVersion': runtime_version,
                        'suiteVersion': suite_version, 'graphVersion': graph_version}
            if any(snapshot.get(key) != value for key, value in expected.items()):
                raise ServiceError(409, '模型或执行版本已变化，不能继续旧搜索。')
            chat = self._conversation(db, run['conversationId'])
            turn = db.execute('SELECT conversation_id,status FROM chat_turns WHERE id=?', (request_id,)).fetchone()
            if (turn != (run['conversationId'], 'pending') or not chat['messages']
                    or chat['messages'][-1].get('id') != 'assistant:' + request_id
                    or chat['messages'][-1].get('status') != 'interrupted'):
                raise ServiceError(409, '会话已有后续消息或该搜索已结束，不能继续旧请求。')
            chat['messages'][-1].update(status='pending', content='')
            chat['updatedAt'] = now()
            db.execute('UPDATE conversations SET updated_at=?,data=? WHERE id=?',
                       (chat['updatedAt'], encode(chat), run['conversationId']))
            run.update(status='running', updatedAt=now(),
                       stage={'id': 'resuming', 'text': '正在恢复已保存的搜索执行。'})
            run.pop('reason', None)
            self._update_run(db, run)
        search_event('run.resumed', request_id, run['conversationId'], run_id=request_id, status='running')
        return run

    def interrupt_run(self, request_id, reason):
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            run = self._run(db, request_id)
            if run['status'] not in ('running', 'pending'):
                return run
            last_stage=run['stage']['id']
            chat = self._conversation(db, run['conversationId'])
            turn = db.execute('SELECT conversation_id,status FROM chat_turns WHERE id=?', (request_id,)).fetchone()
            if turn != (run['conversationId'], 'pending'):
                raise ServiceError(409, '该消息已结束，不能标记为可恢复中断。')
            answer = next((item for item in chat['messages'] if item.get('id') == 'assistant:' + request_id), None)
            if answer is None:
                raise ServiceError(409, '此请求没有对应的助手消息。')
            answer.update(status='interrupted', content=reason)
            chat['updatedAt'] = now()
            db.execute('UPDATE conversations SET updated_at=?,data=? WHERE id=?',
                       (chat['updatedAt'], encode(chat), run['conversationId']))
            run.update(status='interrupted', updatedAt=now(), reason=reason)
            self._update_run(db, run)
        search_event('run.interrupted', request_id, run['conversationId'], run_id=request_id,
                     status='interrupted', step=last_stage)
        return run

    def finish_turn(self,chat_id,result,failed=False,*,memory=None):
        status = 'failed' if failed else 'complete'
        run_status = 'cancelled' if failed and result.get('cancelled') is True else status
        # Keep the existing public-result normalization, including callers that
        # retained the original object and callers that reloaded it after restart.
        result['executionKind'] = 'public'
        with closing(self.connect()) as db,db:
            db.execute('BEGIN IMMEDIATE');chat=self._conversation(db,chat_id)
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
            run = self._run(db, result['id']) if db.execute('SELECT 1 FROM chat_runs WHERE id=?', (result['id'],)).fetchone() else None
            if run is not None and run['status'] != 'running':
                raise ServiceError(409, '请先恢复中断的搜索，再提交结果。')
            answer=next((m for m in chat['messages'] if m.get('id')=='assistant:'+result['id']), None)
            if answer is None:
                raise ServiceError(409, '此请求没有对应的助手消息。')
            answer.update(content=result['text'],status=status,summary=result['summary'],sources=result['sources'],skillId=result['skillId'],kind=result.get('kind','search'))
            for key in ('attachmentContext','attachmentClarification'):
                if result.get(key):
                    answer[key]=result[key]
            if not failed and memory is not None:
                chat['memory']=memory
            chat['updatedAt']=now();db.execute('UPDATE conversations SET updated_at=?,data=? WHERE id=?',(chat['updatedAt'],encode(chat),chat_id))
            db.execute('UPDATE chat_turns SET status=? WHERE id=?',(status,result['id']))
            if run is not None:
                terminal_text = '搜索已取消。' if run_status == 'cancelled' else '搜索执行失败。' if failed else '搜索执行完成。'
                run.update(status=run_status, updatedAt=now(), stage={
                    'id': run_status, 'text': terminal_text,
                })
                if failed:
                    run['reason'] = result['text']
                else:
                    run.pop('reason', None)
                self._update_run(db, run)
            self._save_execution(db,result,'public')
        log_result(result, conversation_id=chat_id, run_id=result['id'] if run is not None else None,
                   status='completed' if run_status=='complete' else run_status)
        return chat

    def migrate_searches(self):
        with closing(self.connect()) as db,db:
            db.execute('BEGIN IMMEDIATE')
            rows=db.execute("SELECT id,created_at,data FROM executions WHERE kind='public' AND id NOT IN (SELECT id FROM chat_turns) ORDER BY created_at DESC LIMIT 100").fetchall()
            for identifier,created,raw in rows:
                if db.execute('SELECT COUNT(*) FROM conversations').fetchone()[0]>=100:break
                value=json.loads(raw);cid='history:'+identifier
                chat={'id':cid,'title':value['task']['question'][:32],'createdAt':created,'updatedAt':created,'messages':[
                    {'id':'user:'+identifier,'role':'user','content':value['task']['question'],'status':'complete','createdAt':created},
                    {'id':'assistant:'+identifier,'role':'assistant','content':value['text'],'status':'complete','createdAt':created,'requestId':identifier,
                     'summary':value['summary'],'sources':value['sources'],'skillId':value['skillId'],'kind':value.get('kind','search')}]}
                db.execute('INSERT OR IGNORE INTO conversations VALUES (?,?,?,?)',(cid,created,created,encode(chat)))
                db.execute("INSERT OR IGNORE INTO chat_turns VALUES (?,?,'complete')",(identifier,cid))

    def for_request(self,identifier):
        self.migrate_searches()
        with closing(self.connect()) as db:
            row=db.execute('SELECT conversation_id FROM chat_turns WHERE id=?',(identifier,)).fetchone()
            if not row:raise ServiceError(404,'此请求没有对应会话。')
            return self._conversation(db,row[0])

    def interrupt_chat_turns(self):
        interrupted=[]
        with closing(self.connect()) as db,db:
            db.execute('BEGIN IMMEDIATE')
            for request_id, cid in db.execute("SELECT id,conversation_id FROM chat_turns WHERE status='pending'").fetchall():
                chat = self._conversation(db, cid)
                message = next((item for item in chat['messages'] if item.get('id') == 'assistant:' + request_id), None)
                prepared = db.execute('SELECT 1 FROM chat_runs WHERE id=?', (request_id,)).fetchone()
                if prepared:
                    run = self._run(db, request_id)
                    if run['status'] not in ('running', 'interrupted'):
                        continue
                    if run['status']=='running':
                        interrupted.append((request_id,cid,request_id))
                    if message is not None:
                        message.update(status='interrupted', content='服务重启中断了搜索，可以继续已保存的执行。')
                    run.update(status='interrupted', updatedAt=now(),
                               reason='服务重启中断了执行，尚未自动继续或重新调用模型。')
                    self._update_run(db, run)
                else:
                    interrupted.append((request_id,cid,None))
                    if message is not None:
                        message.update(status='failed', content='服务重启中断了这条回复，请重新发送消息。')
                    db.execute("UPDATE chat_turns SET status='failed' WHERE id=?", (request_id,))
                chat['updatedAt'] = now()
                db.execute('UPDATE conversations SET updated_at=?,data=? WHERE id=?',
                           (chat['updatedAt'], encode(chat), cid))
        for request_id,cid,run_id in interrupted:
            search_event('run.interrupted' if run_id else 'request.finished', request_id, cid,
                         run_id=run_id, status='interrupted', errorCode='service-restarted')
