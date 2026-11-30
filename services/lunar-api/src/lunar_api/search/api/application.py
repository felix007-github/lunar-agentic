from lunar_api.search.api.chat_stream import chat_response
import asyncio
import hashlib
import json
from contextlib import asynccontextmanager
from pathlib import Path
from importlib.metadata import version

import lunar_gateway
from fastapi import APIRouter, FastAPI, Request

from lunar_api.search.search.agent import SearchAgent
from lunar_api.search.search.chat import ChatAgent
from lunar_api.search.core.paths import SERVICE_ROOT
from lunar_api.search.core.protocol import ServiceError, error_response, read_body, required_text
from lunar_api.search.ai.provider import Provider
from lunar_api.search.ai import provider as provider_module
from lunar_api.search.core import protocol as protocol_module
from lunar_api.search.storage.repository import Repository, now
from lunar_api.search.search.tools import BASE_SKILL, LABELS, TASKS, skill_markdown, task_for
from lunar_api.search.search import agent as agent_module, tools as tools_module
from lunar_api.search.search import graph as graph_module
from lunar_api.search.search import chat as chat_module, projection as projection_module
from lunar_api.search.search import recovery as recovery_module
from lunar_api.search.storage import checkpoints as checkpoints_module
from lunar_api.search.infrastructure import tools_client as tools_client_module
from lunar_api.search.infrastructure.tools_client import ToolsClient

SUITE_VERSION='legal-search-scope-2026-11-10.1'


def identity(provider):
    public=provider.public()
    return {'model':public.get('model'),'host':public.get('host'),'provider':public.get('provider'),'endpointHash':hashlib.sha256(provider.endpoint.encode()).hexdigest()[:16]}


class SearchRuntime:
    """Search module resources and use cases; no internal HTTP transport."""

    repository: Repository
    provider: Provider
    agent: SearchAgent
    tools_client: ToolsClient
    lock: asyncio.Lock
    router: APIRouter



def create_resources(data_dir:Path, *,repository=None,provider=None,tools_client=None):
    directory=Path(data_dir)
    resources=SearchRuntime()
    repository=repository or Repository(directory/'search.sqlite3');provider=provider or Provider()
    tools_client=tools_client or ToolsClient()
    agent=SearchAgent(repository.path.with_name('checkpoints.sqlite3'),tools_client=tools_client)
    lock=asyncio.Lock()
    # Local code identity and remote capability identity are distinct. Bind a
    # fresh manifest to each write; read-only history remains usable offline.
    source=b''.join(Path(module.__file__).read_bytes() for module in (
        tools_module,agent_module,graph_module,chat_module,projection_module,protocol_module,provider_module,
        recovery_module,checkpoints_module,tools_client_module,
    ))
    source+=Path(__file__).read_bytes()
    source=source.replace(b'\r\n',b'\n')
    engine_versions=json.dumps({name:version(name) for name in (
        'langgraph','langgraph-checkpoint','langchain-core','langgraph-checkpoint-sqlite','aiosqlite','mcp',
    )},sort_keys=True).encode()
    local_runtime=hashlib.sha256(source+engine_versions+lunar_gateway.implementation_fingerprint().encode()).hexdigest()[:20]

    @asynccontextmanager
    async def lifespan():
        repository.interrupt_chat_turns()
        yield

    app=APIRouter()
    resources.repository=repository
    resources.provider=provider
    resources.agent=agent
    resources.tools_client=tools_client
    resources.lock=lock
    resources.router=app
    resources.lifespan=lifespan

    async def binding():
        manifest=await tools_client.manifest()
        runtime=hashlib.sha256((local_runtime+'\nlegal-tools/v2:'+manifest['fingerprint']).encode()).hexdigest()[:20]
        return {'manifest':manifest,'runtime':runtime}

    async def optional_binding():
        try:return await binding(),None
        except ServiceError as error:return None,error

    def active(bound=None):
        head=repository.head()
        runtime=bound['runtime'] if bound else None
        incompatible=head.get('model') and (head['model']!=identity(provider) or head.get('runtimeVersion')!=runtime)
        return {**BASE_SKILL,'revision':head['revision'],'fallbackReason':'模型或工具实现改变，已验证 skill 暂不适用。'} if incompatible else head

    def chat_worker(bound=None,error=None):
        return ChatAgent(agent,repository,provider,lambda:identity(provider),SUITE_VERSION,bound['runtime'] if bound else None,
                         manifest=bound['manifest'] if bound else None,local_runtime_version=local_runtime,
                         tools_error=error.message if error else None)

    async def history_worker(chat=None,run=None):
        needs_identity=(run is not None and run['status']=='interrupted') or (chat is not None and any(m.get('status')=='interrupted' for m in chat['messages']))
        if needs_identity:
            bound,error=await optional_binding()
            return chat_worker(bound,error)
        return chat_worker()

    @app.get('/api/legal/state')
    async def state():
        bound,error=await optional_binding()
        skill=active(bound)
        return {'currentSkill':{**skill,'markdown':skill_markdown(skill)},'publishedSkill':repository.head(),'tasks':[task_for(t['id']) for t in TASKS],
                'tools':LABELS,'model':identity(provider),'configured':provider.public().get('configured',False),'searches':repository.searches(),'suiteVersion':SUITE_VERSION,
                'service':'legal-search','running':lock.locked(),'runtimeVersion':bound['runtime'] if bound else None,'conversations':repository.conversations(),
                'localRuntimeVersion':local_runtime,'catalogFingerprint':bound['manifest']['fingerprint'] if bound else None,
                'toolService':{'online':bound is not None,'url':tools_client.url,**({'error':error.message} if error else {})},'execution':agent.execution}

    async def execute(task_id):
        if lock.locked():raise ServiceError(409,'业务 Agent 正在执行另一请求。')
        if not provider.public().get('configured'):raise ServiceError(503,'法律搜索服务尚未配置模型。')
        bound=await binding()
        skill=active(bound)
        if lock.locked():raise ServiceError(409,'业务 Agent 正在执行另一请求。')
        async with lock:
            before=identity(provider)
            async def call(messages):
                return await asyncio.wait_for(provider.complete(messages),90)
            result=await agent.execute(task_for(task_id),skill,call,catalog_fingerprint=bound['manifest']['fingerprint']);result['model']=identity(provider)
            if result['model']!=before:raise ServiceError(409,'模型配置在执行中变化。')
            result['suiteVersion']=SUITE_VERSION;result['runtimeVersion']=bound['runtime'];result['localRuntimeVersion']=local_runtime;result['createdAt']=now();repository.save_execution(result,'public');return result

    @app.post('/api/legal/search')
    async def search(request:Request):
        value=await read_body(request);return await execute(value.get('taskId'))

    @app.get('/api/legal/searches/{identifier}')
    async def search_snapshot(identifier:str):
        return repository.execution(identifier)

    @app.post('/api/legal/conversations')
    async def new_conversation():
        return repository.create_conversation()

    @app.get('/api/legal/conversations/{identifier}')
    async def get_conversation(identifier:str):
        chat=repository.conversation(identifier)
        return await (await history_worker(chat=chat)).recovery.conversation(chat)

    @app.get('/api/legal/chat/requests/{identifier}')
    async def conversation_for_request(identifier:str):
        chat=repository.for_request(identifier)
        return await (await history_worker(chat=chat)).recovery.conversation(chat)

    @app.get('/api/legal/chat/requests/{identifier}/run')
    async def get_run(identifier:str):
        run=repository.run(identifier)
        return await (await history_worker(run=run)).recovery.status(identifier)

    @app.post('/api/legal/chat/requests/{identifier}/resume')
    async def resume_run(identifier:str,request:Request):
        value=await read_body(request)
        if value:raise ServiceError(400,'继续执行只接受空对象，原问题和执行条件由服务端快照恢复。')
        if lock.locked():raise ServiceError(409,'业务 Agent 正在执行另一请求。')
        run=repository.run(identifier)
        worker=chat_worker(await binding()) if run['status']=='interrupted' else chat_worker()
        if run['status']!='complete':
            status=await worker.recovery.status(identifier)
            if not status['resumable']:raise ServiceError(409,status.get('reason') or '此请求不能继续执行。')
            if not provider.public().get('configured'):raise ServiceError(503,'法律搜索服务尚未配置模型。')
        if lock.locked():raise ServiceError(409,'业务 Agent 正在执行另一请求。')
        if 'text/event-stream' in request.headers.get('accept',''):
            return await chat_response(worker,lock,None,None,identifier,None,resume=True)
        async with lock:
            return await worker.resume(identifier)

    @app.post('/api/legal/chat')
    async def chat(request:Request):
        value=await read_body(request)
        message=required_text(value.get('message'),'消息',6000)
        request_id=required_text(value.get('requestId'),'请求编号',120)
        chat_id=required_text(value.get('conversationId'),'会话编号',160)
        if lock.locked():raise ServiceError(409,'业务 Agent 正在回复，请稍后发送。')
        cached=repository.cached_turn(chat_id,message,request_id)
        if cached:
            worker=chat_worker()
            if 'text/event-stream' in request.headers.get('accept',''):
                return await chat_response(worker,lock,chat_id,message,request_id,BASE_SKILL)
            async with lock:return await worker.execute(chat_id,message,request_id,BASE_SKILL)
        if not provider.public().get('configured'):raise ServiceError(503,'法律搜索服务尚未配置模型。')
        bound=await binding()
        worker=chat_worker(bound)
        if lock.locked():raise ServiceError(409,'业务 Agent 正在回复，请稍后发送。')
        if 'text/event-stream' in request.headers.get('accept',''):
            return await chat_response(worker,lock,chat_id,message,request_id,active(bound))
        async with lock:
            return await worker.execute(chat_id,message,request_id,active(bound))

    resources.state=state
    resources.snapshot=search_snapshot
    return resources


def create_app(repository=None,provider=None,tools_client=None):
    """Small isolated test factory; production composition lives in lunar_api.app."""
    resources=create_resources(SERVICE_ROOT/'.data'/'search',repository=repository,provider=provider,tools_client=tools_client)
    @asynccontextmanager
    async def lifespan(app):
        async with resources.lifespan():yield
    app=FastAPI(lifespan=lifespan)
    app.state.search=resources
    app.add_exception_handler(ServiceError,error_response)
    app.include_router(resources.router)
    from lunar_api.http import configure_http
    configure_http(app,port=4321)
    return app
