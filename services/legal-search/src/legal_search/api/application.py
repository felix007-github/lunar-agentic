from legal_search.api.chat_stream import chat_response
import asyncio
import hashlib
import os
import json
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from legal_search.search.agent import SearchAgent
from legal_search.search.chat import ChatAgent
from legal_search.core.paths import SERVICE_ROOT
from legal_search.core.protocol import ServiceError, error_response, read_body, required_text
from legal_search.ai.provider import Provider
from legal_search.storage.repository import Repository, now
from legal_search.search.tools import BASE_SKILL, LABELS, TASKS, skill_markdown, task_for, validate_skill
from legal_search.search import agent as agent_module, tools as tools_module
from legal_search.search import replay as replay_module

SUITE_VERSION='legal-search-scope-2026-11-10.1'


def identity(provider):
    public=provider.public()
    return {'model':public.get('model'),'host':public.get('host'),'provider':public.get('provider'),'endpointHash':hashlib.sha256(provider.endpoint.encode()).hexdigest()[:16]}


def create_app(repository=None,provider=None):
    directory=SERVICE_ROOT/os.getenv('LEGAL_DATA_DIR','.data')
    repository=repository or Repository(directory/'search.sqlite3');provider=provider or Provider();agent=SearchAgent()
    port=int(os.getenv('LEGAL_SEARCH_PORT','4321'));origin='http://127.0.0.1:'+os.getenv('LEGAL_FRONTEND_PORT','4318')
    rsi=os.getenv('RSI_API_URL','http://127.0.0.1:4319').rstrip('/');lock=asyncio.Lock()
    # Normalize relocated imports to their v1 spelling. A package move alone
    # preserves validated versions; all executable tool/agent code stays hashed.
    source=Path(tools_module.__file__).read_bytes()+Path(agent_module.__file__).read_bytes()
    source=source.replace(b'from legal_search.core.protocol import',b'from legal_search.protocol import')
    source=source.replace(b'from legal_search.search.tools import',b'from legal_search.tools import')
    runtime=hashlib.sha256(source).hexdigest()[:20]
    replay_version=hashlib.sha256(Path(replay_module.__file__).read_bytes()).hexdigest()[:20]

    async def deliver():
        while True:
            for result in repository.pending():
                try:
                    async with httpx.AsyncClient(timeout=3,follow_redirects=False) as client:
                        response=await client.post(rsi+'/internal/legal/events',headers={'X-Agent-Service':'legal-search'},json=result)
                        if response.is_success:repository.delivered(result['id'])
                except httpx.HTTPError:break
            await asyncio.sleep(3)

    @asynccontextmanager
    async def lifespan(app):
        repository.interrupt_chat_turns()
        worker=asyncio.create_task(deliver())
        try:yield
        finally:
            worker.cancel()
            with suppress(asyncio.CancelledError):await worker

    app=FastAPI(title='Legal Search Agent',lifespan=lifespan);app.state.repository=repository
    app.add_exception_handler(ServiceError,error_response)
    app.add_middleware(CORSMiddleware,allow_origins=[origin],allow_methods=['GET','POST'],allow_headers=['Content-Type'])

    @app.middleware('http')
    async def local_only(request,call_next):
        if request.headers.get('host')!=f'127.0.0.1:{port}':return JSONResponse({'error':'请通过本地业务服务地址访问。'},status_code=403)
        if request.url.path.startswith('/internal/'):
            if request.headers.get('X-Agent-Service')!='rsi-memory' or request.headers.get('origin'):
                return JSONResponse({'error':'内部接口仅接收本地 RSI 服务调用。'},status_code=403)
        elif request.method=='POST' and request.headers.get('origin')!=origin:
            return JSONResponse({'error':'仅允许本地前端操作。'},status_code=403)
        return await call_next(request)

    def active():
        head=repository.head()
        incompatible=head.get('model') and (head['model']!=identity(provider) or head.get('runtimeVersion')!=runtime)
        return {**BASE_SKILL,'revision':head['revision'],'fallbackReason':'模型或工具实现改变，已验证 skill 暂不适用。'} if incompatible else head

    @app.get('/api/state')
    async def state():
        skill=active()
        return {'currentSkill':{**skill,'markdown':skill_markdown(skill)},'publishedSkill':repository.head(),'tasks':[task_for(t['id']) for t in TASKS],
                'tools':LABELS,'model':identity(provider),'configured':provider.public().get('configured',False),'searches':repository.searches(),'suiteVersion':SUITE_VERSION,
                'service':'legal-search','running':lock.locked(),'runtimeVersion':runtime,'replayVersion':replay_version,'conversations':repository.conversations()}

    async def execute(task_id,skill,kind,replay=None):
        if lock.locked():raise ServiceError(409,'业务 Agent 正在执行另一请求。')
        if not provider.public().get('configured'):raise ServiceError(503,'法律搜索服务尚未配置模型。')
        async with lock:
            before=identity(provider)
            async def call(messages):
                if replay:replay_module.preserve_context(replay,messages)
                return await asyncio.wait_for(provider.complete(messages),90)
            result=await agent.execute(replay['task'] if replay else task_for(task_id),skill,call);result['model']=identity(provider)
            if result['model']!=before:raise ServiceError(409,'模型配置在执行中变化。')
            if replay:result.update(replayOf=replay['id'],replayVersion=replay_version)
            result['suiteVersion']=SUITE_VERSION;result['runtimeVersion']=runtime;result['createdAt']=now();repository.save_execution(result,kind);return result

    @app.post('/api/search')
    async def search(request:Request):
        value=await read_body(request);return await execute(value.get('taskId'),active(),'public')

    @app.get('/api/searches/{identifier}')
    async def search_snapshot(identifier:str):
        return repository.execution(identifier)

    @app.post('/api/conversations')
    async def new_conversation():
        return repository.create_conversation()

    @app.get('/api/conversations/{identifier}')
    async def get_conversation(identifier:str):
        return repository.conversation(identifier)

    @app.get('/api/chat/requests/{identifier}')
    async def conversation_for_request(identifier:str):
        return repository.for_request(identifier)

    @app.post('/api/chat')
    async def chat(request:Request):
        value=await read_body(request)
        message=required_text(value.get('message'),'消息',6000)
        request_id=required_text(value.get('requestId'),'请求编号',120)
        chat_id=required_text(value.get('conversationId'),'会话编号',160)
        if lock.locked():raise ServiceError(409,'业务 Agent 正在回复，请稍后发送。')
        if not provider.public().get('configured'):raise ServiceError(503,'法律搜索服务尚未配置模型。')
        worker=ChatAgent(agent,repository,provider,lambda:identity(provider),SUITE_VERSION,runtime)
        if 'text/event-stream' in request.headers.get('accept',''):
            return await chat_response(worker,lock,chat_id,message,request_id,active())
        async with lock:
            return await worker.execute(chat_id,message,request_id,active())

    @app.post('/internal/execute')
    async def evaluate(request:Request):
        value=await read_body(request);skill=value.get('skill')
        if not isinstance(skill,dict) or not isinstance(skill.get('id'),str):raise ServiceError(400,'请提供完整 skill 快照。')
        validate_skill({k:skill.get(k) for k in ('name','reason','steps')})
        return await execute(value.get('taskId'),skill,'evaluation')

    @app.post('/internal/publish')
    async def publish(request:Request):
        value=await read_body(request)
        if lock.locked():raise ServiceError(409,'业务任务仍在执行，请稍后发布。')
        if value.get('suiteVersion')!=SUITE_VERSION or value.get('runtimeVersion')!=runtime or value.get('model')!=identity(provider) or value.get('gatePassed') is not True:
            raise ServiceError(409,'验证的模型、资料版本或发布门槛不一致。')
        if value.get('replayVersion') is not None and value['replayVersion']!=replay_version:raise ServiceError(409,'重放实现已变化，拒绝发布旧验证结果。')
        if not isinstance(value.get('skill'),dict) or not isinstance(value.get('expectedHead'),dict) or not isinstance(value.get('runId'),str):raise ServiceError(400,'发布参数无效。')
        repository.publish(value['skill'],value['expectedHead'],identity(provider),value['runId']);return await state()

    @app.post('/internal/replay')
    async def replay(request:Request):
        value=await read_body(request);source=repository.execution(required_text(value.get('requestId'),'原请求编号',160))
        replay_module.require_replayable(source)
        if source.get('model')!=identity(provider) or source.get('runtimeVersion')!=runtime or source.get('suiteVersion')!=SUITE_VERSION:
            raise ServiceError(409,'原请求的模型、工具或资料版本已变化，请在当前版本重新提问。')
        if value.get('replayVersion')!=replay_version:raise ServiceError(409,'重放实现已变化，请重新开始验证。')
        skill=value.get('skill')
        if not isinstance(skill,dict) or not isinstance(skill.get('id'),str):raise ServiceError(400,'请提供完整 skill 快照。')
        validate_skill({k:skill.get(k) for k in ('name','reason','steps')})
        return await execute(None,skill,'evaluation',replay=source)

    @app.post('/internal/rollback')
    async def rollback(request:Request):
        value=await read_body(request)
        if lock.locked():raise ServiceError(409,'请等待业务任务结束。')
        if not isinstance(value.get('skillId'),str) or type(value.get('revision')) is not int:raise ServiceError(400,'回退参数无效。')
        repository.rollback(value['skillId'],value['revision']);return await state()

    return app
