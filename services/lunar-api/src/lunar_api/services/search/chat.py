import asyncio
import copy
from functools import partial
from time import monotonic

from anyio import CancelScope
from lunar_ai.services.search.pageindex import is_pageindex_question
from lunar_ai.services.search.summary import summary_markdown

from lunar_api.common.blocking import run_blocking
from lunar_api.common.company_aliases import CompanyAliases
from lunar_api.common.errors import ServiceError
from lunar_api.common.protocol import parse_object
from lunar_api.integrations.search.provider import model_identity
from lunar_api.repositories.search.repository import now
from lunar_api.services.search.attachment import (
    answer_from_attachment, attachments_for, refers_to_previous_attachment,
)
from lunar_api.services.search.context import advance_memory, context_for, conversation_memory
from lunar_api.services.search.contract_answers import answer_contract_question
from lunar_api.services.search.material_answers import answer_material_lookup
from lunar_api.services.search.material_context import (
    choose_material, legacy_attachment_clarification, material_clarification,
    material_clarification_text, materials_for, named_materials, previous_material, relevant_materials,
    resume_material_question,
)
from lunar_api.services.search.material_document import answer_material_document
from lunar_api.services.search.planning import plan_messages, validate_plan
from lunar_api.services.search.projection import AnswerProjection
from lunar_api.services.search.library_qa import answer_library_question
from lunar_api.services.search.scoped_context import recent_scope_turns, resolve_scope_question


class ChatAgent:
    def __init__(
        self, repository, provider, *, document_reader=None, contract_lookup=None,
        contract_company="", material_lookup=None, material_reader=None,
        library_snapshot=None, library_validate=None, company_aliases=None,
    ):
        self.repository = repository
        self.provider = provider
        self.document_reader = document_reader
        self.contract_lookup = contract_lookup
        self.contract_company = contract_company
        self.material_lookup = material_lookup
        self.material_reader = material_reader
        self.library_snapshot = library_snapshot
        self.library_validate = library_validate
        self.company_aliases = company_aliases or CompanyAliases()

    async def execute(
        self, chat_id, message, request_id, emit=None, *,
        attachment_id=None, clarification_request_id=None, library_item_id=None,
    ):
        try:
            return await self._execute(
                chat_id, message, request_id, emit,
                attachment_id=attachment_id, clarification_request_id=clarification_request_id,
                library_item_id=library_item_id,
            )
        except asyncio.CancelledError:
            with CancelScope(shield=True):
                await run_blocking(self.repository.fail_cancelled_turn, chat_id, request_id)
            raise

    async def _execute(
        self, chat_id, message, request_id, emit, *,
        attachment_id, clarification_request_id, library_item_id,
    ):
        chat, cached = await run_blocking(
            self.repository.begin_turn, chat_id, message, request_id,
            attachment_id=attachment_id, clarification_request_id=clarification_request_id,
            library_item_id=library_item_id,
        )
        if cached:
            return {"conversation": chat, "result": cached, "cached": True}
        history = context_for(chat)
        saved_chat = {**chat, "messages": chat["messages"][:-2]}
        attachments=attachments_for(saved_chat) if self.document_reader is not None else []
        materials=materials_for(saved_chat,include_attachments=self.document_reader is not None,
                                include_library=self.material_reader is not None)
        material_candidates=relevant_materials(saved_chat,materials)
        focused=previous_material(saved_chat,materials)
        choice=resume_material_question(saved_chat,materials,message) if library_item_id is None else None
        question=choice['question'] if choice else message
        memory=conversation_memory(chat,question,history)
        previous_attachment=None
        planner_context={**memory}
        if self.contract_lookup is not None and attachment_id is None:
            planner_context['dataBankCompany']=self.contract_company
            aliases=self.company_aliases.variants(self.contract_company)
            if len(aliases)>1:
                planner_context['dataBankCompanyAliases']=list(aliases)
        if self.material_lookup is not None and attachment_id is None:
            planner_context['dataBankMaterials']=True
        if materials:
            # Keep the current candidates and the most recent references in the planner budget.
            current={(item['kind'],item['id']) for item in material_candidates}
            recent=[item for item in reversed(materials) if (item['kind'],item['id']) not in current]
            planner_context['materials']=[*material_candidates,*recent][:60]
            if focused:
                planner_context['previousMaterial']=focused
        if attachments:
            planner_context['attachments']=attachments
            if attachment_id:
                planner_context['selectedAttachmentId']=attachment_id
            elif len(attachments)>1 and refers_to_previous_attachment(message):
                previous_attachment=next((item['attachmentContext'] for item in reversed(saved_chat['messages'])
                                          if item.get('attachmentContext')),None)
                if previous_attachment:
                    planner_context['previousAttachment']={key:previous_attachment[key] for key in ('id','filename')}
        messages = []
        memory_state = None
        trace = []
        calls = 0
        previous = next(
            (item['requestId'] for item in reversed(saved_chat['messages'])
             if item['role']=='assistant' and item.get('status')=='complete' and item.get('requestId')),
            None,
        )
        task = {'id':'chat:'+request_id,'title':message[:32],'question':message}
        created = now()
        model = model_identity(self.provider)
        ai_identity = None
        raw = None
        emitted = False
        understand_attempt = None
        committed = False
        library_retrieval = None

        async def notify(kind,value):
            nonlocal emitted
            if emit is not None:
                if kind=='delta' and value.get('text'):emitted=True
                await emit(kind,value)

        async def query_library(item_id, *, require_explicit_contract=False, search_terms=()):
            nonlocal calls
            if self.library_snapshot is None or self.library_validate is None:
                raise ServiceError(503,'资料库全文问答尚未配置。')
            snapshot = self.library_snapshot
            query = question
            if item_id is not None:
                snapshot = partial(snapshot, item_id=item_id)
                turns = recent_scope_turns(saved_chat['messages'], item_id)
                if turns:
                    await notify('stage', {'text':'正在理解所选资料的追问…'})
                    calls += 1
                    query = await resolve_scope_question(question, turns, self.provider.complete)
            elif require_explicit_contract:
                snapshot = partial(snapshot, require_explicit_contract=True)

            async def complete_library(inputs):
                nonlocal calls
                calls+=1
                return await asyncio.wait_for(self.provider.complete(inputs),90)

            def capture_retrieval(metadata):
                nonlocal library_retrieval
                library_retrieval = metadata

            return await answer_library_question(
                snapshot,self.library_validate,query,complete_library,
                remote=getattr(self.provider,'capability',None),
                search_terms=search_terms,
                on_retrieval=capture_retrieval,
            )

        async def call_model(inputs):
            if emit is None:
                return await asyncio.wait_for(self.provider.complete(inputs),90)
            projector=AnswerProjection();raw=''
            async with asyncio.timeout(90):
                if hasattr(self.provider,'stream'):
                    async for chunk in self.provider.stream(inputs):
                        raw+=chunk
                        if understand_attempt is not None:
                            understand_attempt['output']={'raw':raw,'partial':True}
                        text=projector.feed(chunk)
                        if text:await notify('delta',{'text':text})
                else:
                    raw=await self.provider.complete(inputs)
                    text=projector.feed(raw)
                    if text:await notify('delta',{'text':text})
            return raw
        try:
            binder = getattr(self.provider, 'bind_ai', None)
            if binder is not None:
                self.provider = await binder()
                ai_identity = getattr(self.provider, 'ai_identity', None)
                if ai_identity is None:
                    raise ServiceError(502, 'AI 服务未提供可验证的执行身份。')
                model = model_identity(self.provider)
            if not self.provider.public().get('configured'):
                raise ServiceError(503, '助手尚未配置模型。')
            await notify('start', {'conversationId':chat_id,'requestId':request_id})
            if library_item_id is not None:
                plan={'mode':'library_qa'}
            elif choice:
                plan={'mode':'document'}
                legacy_choice=legacy_attachment_clarification(choice['clarification']) is not None
                trace.append({
                    'id':'material-choice','kind':'resolve_attachment' if legacy_choice else 'resolve_material',
                    'name':'根据序号选择资料',
                    'status':'success' if choice['material'] else 'skipped','durationMs':None,
                    'input':{'index':choice['index'],'questionMessageId':choice['clarification']['questionMessageId']},
                    'output':choice['material'],
                })
            elif attachment_id and not memory.get('memoryCandidates'):
                plan={'mode':'document'}
            else:
                remote=getattr(self.provider, 'capability', None)
                messages=(await remote('search.plan_messages', {'message':message,'history':history,'context':planner_context})
                          if remote is not None else plan_messages(message,history,planner_context))
                await notify('stage',{'text':'正在理解问题与会话上下文…'})
                started=monotonic();calls+=1
                understand_attempt={'id':'understand','kind':'understand_question','name':'理解问题与对话上下文','status':'error','durationMs':None,'input':{'messages':messages},'output':None}
                # An explicit preview owns the question. A memory-only planner response
                # must never reach the answer stream or switch to another document.
                raw=(await asyncio.wait_for(self.provider.complete(messages),90)
                     if attachment_id else await call_model(messages))
                trace.append({'id':'understand','kind':'understand_question','name':'理解问题与对话上下文','status':'success','durationMs':round((monotonic()-started)*1000,2),'input':{'messages':messages},'output':{'raw':raw}})
                parsed=parse_object(raw)
                memory_candidates=memory.pop('memoryCandidates',[])
                memory_state=advance_memory(chat,memory_candidates,parsed.pop('remember',None))
                if memory_state:
                    selected=set(memory_state['messageIds'])
                    memory['remembered']=[*memory.get('remembered',[]),
                                          *({**item,'role':'user'} for item in memory_candidates if item['id'] in selected)]
                plan_options={
                    "has_attachments":bool(attachments),
                    "contract_question":question if 'dataBankCompany' in planner_context else None,
                    "material_question":question if 'dataBankMaterials' in planner_context else None,
                    "contract_company":self.contract_company,
                }
                if materials:
                    plan_options['material_ids']=[item['id'] for item in planner_context['materials']]
                if focused:
                    plan_options['has_previous_material']=True
                plan=({'mode':'document'} if attachment_id else
                    await remote("search.validate_plan", {"value":parsed,"options":plan_options,
                    "aliases":self.company_aliases.as_dict()}) if remote is not None
                    else validate_plan(parsed,**plan_options,company_aliases=self.company_aliases))
                trace[0]['output']['plan']=plan
            scoped_contract = (
                plan['mode'] == 'library_contract'
                and not plan['counterparty']
                and self.library_snapshot is not None
                and self.library_validate is not None
                and is_pageindex_question(question)
            )
            if plan['mode']=='library_contract' and not scoped_contract:
                await notify('stage',{'text':'正在 Data Bank 中查找合同并核对原文…'})
                started=monotonic()
                async def complete_contract(inputs):
                    nonlocal calls
                    calls+=1
                    return await asyncio.wait_for(self.provider.complete(inputs),90)
                result=await answer_contract_question(
                    self.contract_lookup,self.contract_company,plan['counterparty'],question,complete_contract,
                    company_aliases=self.company_aliases, remote=getattr(self.provider, "capability", None),
                    validate=self.library_validate,
                )
                calls+=result.pop('_modelCalls',0)
                trace.append({
                    'id':'library-contract','kind':'library_contract','name':'检索资料库合同并核对原文',
                    'status':'success','durationMs':round((monotonic()-started)*1000,2),
                    'input':{'counterparty':plan['counterparty']},
                    'output':{'itemIds':list(dict.fromkeys(source['itemId'] for source in result['sources']))},
                })
                result.update(task=task,trace=trace,messages=messages,raw=raw,
                    text=summary_markdown(result['summary']),kind='library_contract')
            elif plan['mode']=='library_qa' or scoped_contract:
                await notify('stage',{'text':'正在检索 Data Bank 原文并核对引用…'})
                started=monotonic()
                result=await query_library(
                    library_item_id, require_explicit_contract=scoped_contract,
                    search_terms=plan.get('searchTerms', ()),
                )
                calls+=result.pop('_modelCalls',0)
                trace.append({
                    'id':'library-qa','kind':'library_qa','name':'检索资料库并依据原文回答',
                    'status':'success','durationMs':round((monotonic()-started)*1000,2),
                    'input':{'question':question, **({'libraryItemId':library_item_id} if library_item_id else {})},
                    'output':{'itemIds':list(dict.fromkeys(source['itemId'] for source in result['sources'])),
                              'retrieval':result.get('retrieval',{})},
                })
                result.update(task=task,trace=trace,messages=messages,raw=raw,
                    text=summary_markdown(result['summary']),
                    kind='library_contract' if scoped_contract else 'library_document')
                result.setdefault('evaluation',{'passed':True,'checks':[
                    {'id':'source-snapshot','label':'原文引用与当前资料版本一致','passed':True},
                ],'score':1})
            elif plan['mode']=='library_lookup':
                await notify('stage',{'text':'正在 Data Bank 中查找相关资料…'})
                started=monotonic()
                result=await answer_material_lookup(self.material_lookup,plan['term'],
                    remote=getattr(self.provider, 'capability', None),validate=self.library_validate)
                trace.append({
                    'id':'library-lookup','kind':'library_lookup','name':'检索 Data Bank 相关资料',
                    'status':'success','durationMs':round((monotonic()-started)*1000,2),
                    'input':{'term':plan['term']},
                    'output':{
                        'itemIds':list(dict.fromkeys(source['itemId'] for source in result['sources'])),
                        'total':result.get('total',len(result['sources'])),
                    },
                })
                result.update(task=task,trace=trace,messages=messages,raw=raw,
                    text=summary_markdown(result['summary']),kind='library_lookup')
            else:
                material=choice['material'] if choice else None
                if plan['mode']=='document' and not choice:
                    previous_reference=focused if plan.get('usePreviousMaterial') else None
                    if previous_attachment and plan.get('usePreviousAttachment'):
                        previous_reference={'kind':'attachment','id':previous_attachment['id']}
                    material=choose_material(materials,message,candidates=material_candidates,
                        selected_attachment_id=attachment_id,material_id=plan.get('materialId'),
                        previous_material=previous_reference)
                evidence=None
                clarification=None
                if material:
                    is_attachment=material['kind']=='attachment'
                    await notify('stage',{'text':'正在读取原文并整理回复…'})
                    started=monotonic()
                    async def complete(inputs):
                        nonlocal calls
                        calls+=1
                        return await self.provider.complete(inputs)
                    async with asyncio.timeout(120):
                        remote=getattr(self.provider,'capability',None)
                        if is_attachment:
                            attachment={'id':material['id'],'filename':material['title']}
                            content,evidence=await answer_from_attachment(
                                self.document_reader,chat_id,attachment,question,history,memory,complete,remote=remote,
                            )
                            calls+=evidence.pop('_modelCalls',0)
                            step={'id':'attachment','kind':'read_attachment','name':'读取会话 HTML',
                                  'input':attachment,'output':evidence}
                        else:
                            result=await answer_material_document(
                                self.material_reader,material['id'],question,history,memory,complete,remote=remote,
                                query_library=query_library,validate=self.library_validate,
                            )
                            calls+=result.pop('_modelCalls',0)
                            step={'id':'library-document','kind':'read_material','name':'读取 Data Bank 原文',
                                  'input':material,'output':{'id':material['id'],**result.get('documentContext',{})}}
                    trace.append({**step,'status':'success','durationMs':round((monotonic()-started)*1000,2)})
                elif plan['mode']=='document':
                    options=named_materials(materials,question) or material_candidates
                    if choice or options:
                        clarification=choice['clarification'] if choice else material_clarification('user:'+request_id,options)
                        content=material_clarification_text(clarification['options'],invalid_choice=bool(choice))
                    else:
                        content='请指定要读取的资料，或先在 Data Bank 中查找资料。'
                elif plan['mode']=='reply':
                    content=plan['content'].strip()
                else:
                    raise ServiceError(502,'模型返回的问题理解结果无效。')
                if material and material['kind']=='library':
                    result.update(kind='library_document',text=summary_markdown(result['summary']))
                else:
                    summary={'conclusion':content,'points':[],'limitations':'依据本轮选定的会话附件。' if evidence else '本轮为对话说明或澄清，未执行资料检索。'}
                    result={'sources':[],'summary':summary,'text':summary['conclusion'],'kind':'reply'}
                    if evidence:
                        result.update(kind='document',attachmentContext=evidence,materialContext=material)
                if clarification:
                    result['materialClarification']=clarification
                    if legacy_clarification:=legacy_attachment_clarification(clarification):
                        result['attachmentClarification']=legacy_clarification
                result.update(task=task,trace=trace,messages=messages,raw=raw)
            if model_identity(self.provider)!=model:raise ServiceError(409,'模型配置在执行中变化。')
            result.update(id=request_id,conversationId=chat_id,previousRequestId=previous,
                          calls=calls,model=model,createdAt=created)
            if ai_identity is not None:result['aiIdentity']=copy.deepcopy(ai_identity)
            if emit is not None and not emitted:await notify('delta',{'text':result['text']})
            await notify('stage',{'text':'正在校验结果并保存本轮记录…'})
            def commit():
                nonlocal committed
                value=self.repository.finish_turn(chat_id,result,**({'memory':memory_state} if memory_state else {}))
                committed=True
                return value
            completed=await run_blocking(commit)
            return {'conversation':completed,'result':result,'cached':False}
        except (Exception,asyncio.CancelledError) as error:
            if committed:
                if isinstance(error,asyncio.CancelledError):raise
                raise ServiceError(503,'结果已保存，请刷新会话查看。') from error
            cancelled=isinstance(error,asyncio.CancelledError)
            text='连接已断开，本轮回复未完成。' if cancelled else error.message if isinstance(error,ServiceError) else '回复暂时失败，请稍后重新发送。'
            if understand_attempt is not None and not any(s.get('kind')=='understand_question' for s in trace):trace.append(understand_attempt)
            trace.append({'id':'error','kind':'execution_error','name':'本轮执行失败','status':'error','durationMs':None,'input':None,'output':{'error':text}})
            summary={'conclusion':text,'points':[],'limitations':'回复未完成，不作为法律依据。'}
            result={'id':request_id,'conversationId':chat_id,'previousRequestId':previous,'task':task,
                    'sources':[],'trace':trace,'traceCoverage':'partial','messages':messages,'raw':None,
                    'summary':summary,'text':text,'kind':'error','calls':calls,'model':model,'createdAt':created}
            if ai_identity is not None:result['aiIdentity']=copy.deepcopy(ai_identity)
            if library_retrieval is not None:result['retrieval']=library_retrieval
            if cancelled:result['cancelled']=True
            await run_blocking(self.repository.finish_turn, chat_id,result,failed=True)
            if cancelled:raise
            raise ServiceError(error.status if isinstance(error,ServiceError) else 502,text) from error
