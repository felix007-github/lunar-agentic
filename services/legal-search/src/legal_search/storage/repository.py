import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

from legal_search.core.protocol import ServiceError
from legal_search.search.tools import BASE_SKILL, validate_skill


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
                CREATE TABLE IF NOT EXISTS outbox(id TEXT PRIMARY KEY,data TEXT NOT NULL,sent INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS conversations(id TEXT PRIMARY KEY,created_at TEXT NOT NULL,updated_at TEXT NOT NULL,data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS chat_turns(id TEXT PRIMARY KEY,conversation_id TEXT NOT NULL,status TEXT NOT NULL);
            ''')
            db.execute('INSERT OR IGNORE INTO skills VALUES (?,?)',(BASE_SKILL['id'],encode(BASE_SKILL)))
            db.execute('INSERT OR IGNORE INTO head VALUES (1,?,0)',(BASE_SKILL['id'],))
    def connect(self):return sqlite3.connect(self.path,timeout=5)
    def head(self):
        with closing(self.connect()) as db:
            identifier,revision=db.execute('SELECT skill_id,revision FROM head WHERE id=1').fetchone()
            return {**json.loads(db.execute('SELECT data FROM skills WHERE id=?',(identifier,)).fetchone()[0]),'revision':revision}
    def save_execution(self,value,kind):
        with closing(self.connect()) as db,db:
            self._save_execution(db,value,kind)
    def _save_execution(self,db,value,kind):
        value['executionKind']=kind
        db.execute('INSERT INTO executions VALUES (?,?,?,?)',(value['id'],now(),kind,encode(value)))
        db.execute('INSERT INTO outbox(id,data,sent) VALUES (?,?,0)',(value['id'],encode(value)))
    def searches(self):
        with closing(self.connect()) as db:return [json.loads(r[0]) for r in db.execute("SELECT data FROM executions WHERE kind='public' ORDER BY created_at DESC LIMIT 5")]
    def execution(self,identifier):
        with closing(self.connect()) as db:
            row=db.execute("SELECT data FROM executions WHERE id=? AND kind='public'",(identifier,)).fetchone()
            if not row:raise ServiceError(404,'业务搜索记录不存在。')
            return json.loads(row[0])
    def pending(self):
        with closing(self.connect()) as db:return [json.loads(r[0]) for r in db.execute('SELECT data FROM outbox WHERE sent=0 ORDER BY rowid LIMIT 10')]
    def delivered(self,identifier):
        with closing(self.connect()) as db,db:db.execute('UPDATE outbox SET sent=1 WHERE id=?',(identifier,))
    def publish(self,skill,expected,model,run_id):
        validate_skill({k:skill.get(k) for k in ('name','reason','steps')})
        if not isinstance(skill.get('id'),str) or not skill['id'].startswith('legal-skill-') or len(skill['id'])>100:raise ServiceError(400,'候选 skill ID 无效。')
        if skill.get('model')!=model:raise ServiceError(409,'业务模型与候选验证模型不同。')
        with closing(self.connect()) as db,db:
            db.execute('BEGIN IMMEDIATE')
            head=db.execute('SELECT skill_id,revision FROM head WHERE id=1').fetchone()
            old=db.execute('SELECT data FROM skills WHERE id=?',(skill['id'],)).fetchone()
            if old and json.loads(old[0]).get('validationRunId')==run_id and head[0]==skill['id']:return
            if head!=(expected.get('id'),expected.get('revision')) or skill.get('parentId')!=head[0]:raise ServiceError(409,'业务 skill 已变化，拒绝覆盖新版本。')
            stored={**skill,'validationRunId':run_id}
            db.execute('INSERT INTO skills VALUES (?,?)',(stored['id'],encode(stored)))
            db.execute('UPDATE head SET skill_id=?,revision=revision+1 WHERE id=1',(stored['id'],))
    def rollback(self,identifier,revision):
        with closing(self.connect()) as db,db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT skill_id,revision FROM head WHERE id=1').fetchone()!=(identifier,revision):raise ServiceError(409,'业务 skill 版本已改变。')
            skill=json.loads(db.execute('SELECT data FROM skills WHERE id=?',(identifier,)).fetchone()[0])
            if not skill.get('parentId'):raise ServiceError(400,'当前已是初始 skill。')
            db.execute('UPDATE head SET skill_id=?,revision=revision+1 WHERE id=1',(skill['parentId'],))

    def _conversation(self,db,identifier):
        row=db.execute('SELECT data FROM conversations WHERE id=?',(identifier,)).fetchone()
        if not row:raise ServiceError(404,'会话不存在。')
        return json.loads(row[0])

    def conversation(self,identifier):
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

    def begin_turn(self,chat_id,message,request_id):
        with closing(self.connect()) as db,db:
            db.execute('BEGIN IMMEDIATE');chat=self._conversation(db,chat_id)
            old=db.execute('SELECT conversation_id,status FROM chat_turns WHERE id=?',(request_id,)).fetchone()
            if old:
                user=next((m for m in chat['messages'] if m.get('id')=='user:'+request_id),None)
                if old[0]!=chat_id or not user or user['content']!=message:raise ServiceError(409,'请求编号已用于其他消息。')
                if old[1]=='complete':return chat,json.loads(db.execute('SELECT data FROM executions WHERE id=?',(request_id,)).fetchone()[0])
                raise ServiceError(409,'这条消息正在处理或已失败，请查看会话后再发送新消息。')
            if db.execute('SELECT 1 FROM executions WHERE id=?',(request_id,)).fetchone():raise ServiceError(409,'请求编号已用于另一条业务记录。')
            if len(chat['messages'])>=100:raise ServiceError(400,'当前会话已达 100 条消息，请新建对话。')
            chat['messages'].extend([{'id':'user:'+request_id,'role':'user','content':message,'status':'complete','createdAt':now()},
                                     {'id':'assistant:'+request_id,'role':'assistant','content':'','status':'pending','createdAt':now(),'requestId':request_id}])
            if chat['title']=='新的对话':chat['title']=message[:32]
            chat['updatedAt']=now();db.execute('UPDATE conversations SET updated_at=?,data=? WHERE id=?',(chat['updatedAt'],encode(chat),chat_id))
            db.execute("INSERT INTO chat_turns VALUES (?,?,'pending')",(request_id,chat_id))
            return chat,None

    def finish_turn(self,chat_id,result,failed=False):
        with closing(self.connect()) as db,db:
            db.execute('BEGIN IMMEDIATE');chat=self._conversation(db,chat_id)
            answer=next(m for m in chat['messages'] if m.get('id')=='assistant:'+result['id'])
            answer.update(content=result['text'],status='failed' if failed else 'complete',summary=result['summary'],sources=result['sources'],skillId=result['skillId'],kind=result.get('kind','search'))
            chat['updatedAt']=now();db.execute('UPDATE conversations SET updated_at=?,data=? WHERE id=?',(chat['updatedAt'],encode(chat),chat_id))
            db.execute('UPDATE chat_turns SET status=? WHERE id=?',('failed' if failed else 'complete',result['id']))
            self._save_execution(db,result,'public')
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
        with closing(self.connect()) as db,db:
            for cid, in db.execute("SELECT DISTINCT conversation_id FROM chat_turns WHERE status='pending'").fetchall():
                chat=self._conversation(db,cid)
                for message in chat['messages']:
                    if message.get('status')=='pending':message.update(status='failed',content='服务重启中断了这条回复，请重新发送消息。')
                db.execute('UPDATE conversations SET data=? WHERE id=?',(encode(chat),cid))
            db.execute("UPDATE chat_turns SET status='failed' WHERE status='pending'")
