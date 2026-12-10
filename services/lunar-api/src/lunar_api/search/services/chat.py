
from lunar_api.common.blocking import run_blocking
from anyio import CancelScope
import copy
import asyncio
import json
from time import monotonic
from lunar_api.common.errors import ServiceError
from lunar_api.common.protocol import parse_object
from lunar_api.search.storage.repository import now
from lunar_api.search.services.projection import AnswerProjection
from lunar_api.search.services.graph import GRAPH_VERSION
from lunar_api.search.services.recovery import ChatRecovery
from lunar_api.search.services.attachment_context import (
    answer_from_attachment, attachment_clarification_text, attachments_for, choose_attachment,
    refers_to_previous_attachment, resume_attachment_question,
)
from lunar_api.search.services.conversation_context import advance_memory, context_for, conversation_memory
from lunar_api.search.infrastructure.tools_client import ToolsUnavailable


def plan_messages(message,history,context=None):
    instructions='''你是法律资料搜索 Agent 的意图路由器，只决定下一步，不直接回答资料内容。
用户可以自由提问、补充条件或追问。历史仅用于理解指代与表达要求，不是已核验法律依据。
当前检索主题仅支持合同交付、合同付款；资料是否可用以工具返回为准，不得声称存在预置资料或已连接外部数据库。
涉及资料内容的检索、解释、总结、改写一律返回 search，包括“把刚才的内容再简短一点”“用表格回答”等追问；此时继承历史用户消息中的地区、年份和主题，后续搜索工具会重新取得依据。绝不能在 reply.content 中复述、改写旧答案、列出资料或引用编号。
search 格式：{"mode":"search","jurisdiction":"用户要求的地区中文名","yearFrom":起始年份整数,"topic":"合同 交付或合同 付款"}。
地区仅从用户明确表达或历史用户消息继承，不能擅自默认某州；纽约州/New York、新泽西州/New Jersey、加州/California 用中文名。未指定年份时 yearFrom=0。
工具目前只支持起始年份下限。用户要求截止年份、时间区间或排除条件而无法准确表达时，应澄清或说明限制，不要擅自改成另一种条件。
只有问候、能力说明、缺少地区需追问、任务不在当前资料范围时才返回 reply：{"mode":"reply","content":"自然简短的中文回复或澄清问题"}。不要凭模型知识输出法律结论。
示例：历史用户要求“纽约州2024年及以后的合同交付资料”，本轮“把刚才的内容再简短一点”，必须返回 {"mode":"search","jurisdiction":"纽约州","yearFrom":2024,"topic":"合同 交付"}，由后续总结器处理简短要求。
只输出 JSON。'''
    context=context or {}
    if context.get('attachments'):
        instructions+='''\n有 attachments 时，可使用 {"mode":"document"}。
如果问题涉及会话的 HTML 内容、摘要、某个章节或对文档答案的继续追问，优先返回 document，由后续步骤读取原文回答。
多份附件且意图不明确时也返回 document，由服务端询问用户选哪份。用户在询问外部法律资料时仍使用 search。'''
        if context.get('previousAttachment'):
            instructions+='''\npreviousAttachment 是上一条文档回答使用的附件。只有用户明确在延续对该文件的提问、且没有另选附件时，返回 {"mode":"document","usePreviousAttachment":true}。'''
    if history or context:
        instructions+='''\nremembered 是用户先前定下的要求，earlierMessages 是可能相关的原消息，均只用于理解会话。按用户最近明确表达的要求处理冲突。
当用户仅询问自己以前定下的要求、决定或待办时，可以基于原始用户消息使用 reply。'''
    if context.get('memoryCandidates'):
        instructions+='''\nmemoryCandidates 是已移出最近历史的用户原话，也可用于本轮理解。
在路由 JSON 中额外返回 remember 数组，列出包含后续仍适用的目标、格式、约束、已确认决定或未完成事项的候选消息 ID。
保留仍有价值的指令，即使与本轮问题无关。仅选择给定 ID；一次性问候和无后续价值的问题不保留。没有时返回空数组。'''
    return [{'role':'system','content':instructions},
            {'role':'user','content':json.dumps({'history':history,'message':message,**context},ensure_ascii=False)}]


def validate_plan(value, *, has_attachments=False):
    if has_attachments and value == {'mode':'document'}:
        return value
    if has_attachments and value == {'mode':'document','usePreviousAttachment':True} and value['usePreviousAttachment'] is True:
        return value
    if value.get('mode')=='reply' and set(value)=={'mode','content'} and isinstance(value.get('content'),str) and 0<len(value['content'].strip())<=5000:
        if '[DEMO-' in value['content']:raise ServiceError(502,'问题理解步骤未检索资料，不能直接返回资料引用。请重新发送问题。')
        return value
    if value.get('mode')=='search' and set(value)=={'mode','jurisdiction','yearFrom','topic'}:
        if isinstance(value['jurisdiction'],str) and 0<len(value['jurisdiction'].strip())<=80 and type(value['yearFrom']) is int and 0<=value['yearFrom']<=2100 and value['topic'] in ('合同 交付','合同 付款'):return value
    raise ServiceError(502,'模型返回的问题理解结果无效。')


class ChatAgent:
    def __init__(self,agent,repository,provider,identity,suite_version,runtime,*,manifest=None,local_runtime_version=None,tools_error=None,document_reader=None):
        self.agent,self.repository,self.provider=agent,repository,provider
        self.identity,self.suite_version,self.runtime=identity,suite_version,runtime
        self.manifest=copy.deepcopy(manifest)
        self.catalog_fingerprint=manifest['fingerprint'] if manifest else None
        self.local_runtime_version=local_runtime_version
        self.document_reader=document_reader
        self.recovery=ChatRecovery(agent,repository,identity,suite_version,runtime,tools_error=tools_error)

    async def resume(self,request_id,emit=None):
        run=await run_blocking(self.repository.run, request_id)
        if run['status']=='complete':
            return {'conversation':await self.recovery.conversation(await run_blocking(self.repository.conversation, run['conversationId'])),
                    'result':await run_blocking(self.repository.execution, request_id),'cached':True}
        status=await self.recovery.status(request_id)
        if not status['resumable']:
            raise ServiceError(409,status.get('reason') or '此请求不能继续执行。')
        if not self.provider.public().get('configured'):
            raise ServiceError(503,'法律搜索服务尚未配置模型。')
        claimed=False
        def claim():
            nonlocal claimed
            value=self.repository.claim_run(request_id,self.identity(),self.runtime,self.suite_version,GRAPH_VERSION)
            claimed=True
            return value
        try:
            run=await run_blocking(claim)
            snapshot=run['snapshot']
            return await self.execute(run['conversationId'],snapshot['task']['question'],request_id,
                                      snapshot['skill'],emit=emit,_prepared=snapshot)
        except asyncio.CancelledError:
            if claimed:
                with CancelScope(shield=True):
                    await run_blocking(self.repository.interrupt_run,request_id,'连接已断开，可继续已保存的搜索执行。')
            raise

    async def execute(self,chat_id,message,request_id,skill,emit=None,*,attachment_id=None,clarification_request_id=None,_prepared=None):
        try:
            return await self._execute(chat_id,message,request_id,skill,emit,
                                       attachment_id=attachment_id,clarification_request_id=clarification_request_id,_prepared=_prepared)
        except asyncio.CancelledError:
            with CancelScope(shield=True):
                await run_blocking(self.repository.fail_unprepared_turn,chat_id,request_id)
            raise

    async def _execute(self,chat_id,message,request_id,skill,emit=None,*,attachment_id=None,clarification_request_id=None,_prepared=None):
        if _prepared is None:
            chat,cached=await run_blocking(self.repository.begin_turn,
                chat_id,message,request_id,attachment_id=attachment_id,
                clarification_request_id=clarification_request_id,
            )
            if cached:return {'conversation':await self.recovery.conversation(chat),'result':cached,'cached':True}
        else:
            chat=await run_blocking(self.repository.conversation, chat_id)
        prepared=copy.deepcopy(_prepared)
        durable=self.agent.checkpoint_path is not None
        history=copy.deepcopy(prepared['history']) if prepared else context_for(chat)
        attachments=attachments_for(chat) if self.document_reader is not None and not prepared else []
        choice=resume_attachment_question(chat,attachments,message)
        question=choice['question'] if choice else message
        memory=copy.deepcopy(prepared.get('memoryContext',{})) if prepared else conversation_memory(chat,question,history)
        previous_attachment=None
        planner_context={**memory}
        if attachments:
            planner_context['attachments']=attachments
            if attachment_id:
                planner_context['selectedAttachmentId']=attachment_id
            elif len(attachments)>1 and refers_to_previous_attachment(message):
                previous_attachment=next((item['attachmentContext'] for item in reversed(chat['messages'][:-2])
                                          if item.get('attachmentContext')),None)
                if previous_attachment:
                    planner_context['previousAttachment']={key:previous_attachment[key] for key in ('id','filename')}
        messages=[]
        if prepared:
            messages=copy.deepcopy(prepared['messages'])
        elif not choice:
            messages=plan_messages(message,history,planner_context)
        memory_state=copy.deepcopy(prepared.get('memoryState')) if prepared else None
        trace=copy.deepcopy(prepared['trace']) if prepared else []
        calls=prepared['calls'] if prepared else 0
        previous=prepared['previousRequestId'] if prepared else next((m['requestId'] for m in reversed(chat['messages'][:-2]) if m['role']=='assistant' and m.get('status')=='complete' and m.get('requestId')),None)
        task=copy.deepcopy(prepared['task']) if prepared else {'id':'chat:'+request_id,'title':message[:32],'question':message,'jurisdiction':'','yearFrom':0,'topic':''}
        created=prepared['createdAt'] if prepared else now()
        model=copy.deepcopy(prepared['model']) if prepared else self.identity()
        raw=prepared['raw'] if prepared else None
        summary_attempt=None
        emitted=False
        understand_attempt=None
        search_trace=[]
        search_started=bool(prepared)
        committing=False
        committed=False
        async def notify(kind,value):
            nonlocal emitted
            if emit is not None:
                if kind=='delta' and value.get('text'):emitted=True
                await emit(kind,value)
        async def call_model(inputs,mode):
            if emit is None:
                return await asyncio.wait_for(self.provider.complete(inputs),90)
            projector=AnswerProjection(mode);raw=''
            async with asyncio.timeout(90):
                if hasattr(self.provider,'stream'):
                    async for chunk in self.provider.stream(inputs):
                        raw+=chunk
                        attempt=summary_attempt if mode=='summary' else understand_attempt
                        if attempt is not None:attempt['output']={'raw':raw,'partial':True}
                        text=projector.feed(chunk)
                        if text:await notify('delta',{'text':text})
                else:
                    raw=await self.provider.complete(inputs)
                    text=projector.feed(raw)
                    if text:await notify('delta',{'text':text})
            return raw
        try:
            await notify('start',{'conversationId':chat_id,'requestId':request_id})
            if choice:
                plan={'mode':'document'}
                trace.append({
                    'id':'attachment-choice','kind':'resolve_attachment','name':'根据序号选择会话附件',
                    'status':'success' if choice['attachment'] else 'skipped','durationMs':None,
                    'input':{'index':choice['index'],'questionMessageId':choice['clarification']['questionMessageId']},
                    'output':choice['attachment'],
                })
            elif prepared is None:
                await notify('stage',{'text':'正在理解问题与会话上下文…'})
                started=monotonic();calls+=1
                understand_attempt={'id':'understand','kind':'understand_question','name':'理解问题与对话上下文','status':'error','durationMs':None,'input':{'messages':messages},'output':None}
                raw=await call_model(messages,'reply')
                trace.append({'id':'understand','kind':'understand_question','name':'理解问题与对话上下文','status':'success','durationMs':round((monotonic()-started)*1000,2),'input':{'messages':messages},'output':{'raw':raw}})
                parsed=parse_object(raw)
                candidates=memory.pop('memoryCandidates',[])
                memory_state=advance_memory(chat,candidates,parsed.pop('remember',None))
                if memory_state:
                    selected=set(memory_state['messageIds'])
                    memory['remembered']=[*memory.get('remembered',[]),
                                          *({**item,'role':'user'} for item in candidates if item['id'] in selected)]
                plan=validate_plan(parsed,has_attachments=bool(attachments));trace[0]['output']['plan']=plan
            else:
                plan={'mode':'search'}
                saved=await self.agent.snapshot(request_id)
                if saved is not None:search_trace=copy.deepcopy(saved.values.get('trace',[]))
                await notify('stage',{'text':'正在从已保存的执行进度继续…'})
            if plan['mode']=='search':
                search_started=True
                if prepared is None:
                    task.update(jurisdiction=plan['jurisdiction'].strip(),yearFrom=plan['yearFrom'],topic=plan['topic'])
                    if self.manifest is None:
                        self.manifest=await self.agent.tools_client.manifest()
                        self.catalog_fingerprint=self.manifest['fingerprint']
                    if durable:
                        prepared={'task':copy.deepcopy(task),'skill':copy.deepcopy(skill),'history':copy.deepcopy(history),
                                  'trace':copy.deepcopy(trace),'messages':copy.deepcopy(messages),'raw':raw,
                                  'previousRequestId':previous,'calls':calls,'createdAt':created,'model':copy.deepcopy(model),
                                  'runtimeVersion':self.runtime,'suiteVersion':self.suite_version,'graphVersion':GRAPH_VERSION,
                                  'requestId':request_id,'conversationId':chat_id,'manifest':copy.deepcopy(self.manifest),
                                  'catalogFingerprint':self.catalog_fingerprint,'localRuntimeVersion':self.local_runtime_version,
                                  'memoryContext':copy.deepcopy(memory),'memoryState':copy.deepcopy(memory_state)}
                        await run_blocking(self.repository.prepare_run, chat_id,request_id,prepared)
                await notify('stage',{'text':'正在检索资料并读取原文…'})
                async def on_step(step):
                    search_trace.append(copy.deepcopy(step))
                    suffix='已跳过' if step.get('status')=='skipped' else '已完成'
                    if durable:await run_blocking(self.repository.save_run_stage, request_id,{'id':step['kind'],'text':step['name']+suffix})
                    await notify('stage',{'text':step.get('name',step.get('kind','工具执行'))+suffix,'step':{'kind':step.get('kind'),'status':step.get('status'),'durationMs':step.get('durationMs')}})
                async def on_tools(sources,steps):
                    text=f'已取得 {len(sources)} 条资料，正在生成回答…' if sources else '没有符合条件的资料，跳过模型总结。'
                    await notify('stage',{'text':text})
                async def summarize(inputs):
                    nonlocal calls,summary_attempt
                    inputs[1:1]=[{'role':'system','content':'历史对话用于理解指代与表达要求；事实总结只能由本轮 documents 支持，之前的助手回答不是新证据。'},*copy.deepcopy(history)]
                    if memory:
                        inputs[2:2]=[{'role':'user','content':json.dumps(memory,ensure_ascii=False)}]
                    calls=await run_blocking(self.repository.record_run_call, request_id) if durable else calls+1
                    summary_attempt={'id':'summary-attempt','kind':'summary_attempt','name':'总结模型调用或结果校验失败','status':'error','durationMs':None,'input':{'messages':copy.deepcopy(inputs)},'output':None}
                    answer=await call_model(inputs,'summary');summary_attempt['output']={'raw':answer};return answer
                result=await self.agent.execute(task,skill,summarize,on_tools=on_tools if emit is not None else None,
                                                on_step=on_step,run_id=request_id if durable else None,resume=_prepared is not None,
                                                catalog_fingerprint=prepared.get('catalogFingerprint') if prepared else self.catalog_fingerprint)
                result.update(kind='search',trace=[*trace,*result['trace']])
            else:
                previous_id=previous_attachment['id'] if previous_attachment and plan.get('usePreviousAttachment') else None
                attachment=choice['attachment'] if choice else None
                if plan['mode']=='document' and not choice:
                    attachment=choose_attachment(attachments,message,attachment_id,previous_id)
                evidence=None
                clarification=None
                if attachment:
                    await notify('stage',{'text':'正在读取附件并整理回复…'})
                    started=monotonic()
                    async def complete(inputs):
                        nonlocal calls
                        calls+=1
                        return await self.provider.complete(inputs)
                    async with asyncio.timeout(120):
                        content,evidence=await answer_from_attachment(
                            self.document_reader,chat_id,attachment,question,history,memory,complete
                        )
                    trace.append({'id':'attachment','kind':'read_attachment','name':'读取会话 HTML','status':'success',
                                  'durationMs':round((monotonic()-started)*1000,2),'input':attachment,'output':evidence})
                elif plan['mode']=='document':
                    clarification=choice['clarification'] if choice else {
                        'questionMessageId':'user:'+request_id,'options':attachments,
                    }
                    content=attachment_clarification_text(clarification['options'],invalid_choice=bool(choice))
                else:
                    content=plan['content'].strip()
                summary={'conclusion':content,'points':[],'limitations':'依据本轮选定的会话附件。' if evidence else '本轮为对话说明或澄清，未执行资料检索。'}
                result={'task':task,'skillId':skill['id'],'sources':[],'trace':trace,'messages':messages,'raw':raw,'summary':summary,'text':summary['conclusion'],'kind':'reply',
                        'evaluation':{'passed':True,'checks':[],'score':0,'notApplicable':True,'limitation':'本轮没有检索，不应用检索回归评分。'}}
                if evidence:
                    result.update(kind='document',attachmentContext=evidence)
                if clarification:
                    result['attachmentClarification']=clarification
            if self.identity()!=model:raise ServiceError(409,'模型配置在执行中变化。')
            result.update(id=request_id,conversationId=chat_id,previousRequestId=previous,calls=calls,model=model,suiteVersion=self.suite_version,runtimeVersion=self.runtime,createdAt=created,
                          catalogFingerprint=self.catalog_fingerprint,localRuntimeVersion=self.local_runtime_version)
            if emit is not None and not emitted:await notify('delta',{'text':result['text']})
            await notify('stage',{'text':'正在校验结果并保存本轮记录…'})
            committing=True
            def commit():
                nonlocal committed
                value=self.repository.finish_turn(chat_id,result,**({'memory':memory_state} if memory_state else {}))
                committed=True
                return value
            completed=await run_blocking(commit)
            committing=False;committed=True
            return {'conversation':await self.recovery.conversation(completed),'result':result,'cached':False}
        except (Exception,asyncio.CancelledError) as error:
            if committed:
                if isinstance(error,asyncio.CancelledError):raise
                raise ServiceError(503,'结果已保存，请刷新会话查看。') from error
            if committing and durable and prepared:
                await run_blocking(self.repository.interrupt_run, request_id,'结果提交未完成，可以从已保存的执行进度继续。')
                raise ServiceError(503,'结果提交未完成，请刷新会话后继续执行。') from error
            if isinstance(error,ToolsUnavailable) and durable and prepared:
                await run_blocking(self.repository.interrupt_run, request_id,error.message)
                raise
            cancelled=isinstance(error,asyncio.CancelledError)
            text='连接已断开，本轮回复未完成。' if cancelled else error.message if isinstance(error,ServiceError) else '回复暂时失败，请稍后重新发送。'
            if understand_attempt is not None and not any(s.get('kind')=='understand_question' for s in trace):trace.append(understand_attempt)
            trace.extend(search_trace)
            if summary_attempt and not any(step['kind']=='compose_summary' for step in search_trace):trace.append(summary_attempt)
            trace.append({'id':'error','kind':'execution_error','name':'本轮执行失败','status':'error','durationMs':None,'input':None,'output':{'error':text}})
            summary={'conclusion':text,'points':[],'limitations':'回复未完成，不作为法律依据。'}
            result={'id':request_id,'conversationId':chat_id,'previousRequestId':previous,'task':task,'skillId':skill['id'],'sources':[],'trace':trace,'traceCoverage':'partial','messages':messages,'raw':None,'summary':summary,'text':text,'kind':'error','calls':calls,
                    'model':model,'suiteVersion':self.suite_version,'runtimeVersion':self.runtime,'createdAt':created,
                    'catalogFingerprint':self.catalog_fingerprint,'localRuntimeVersion':self.local_runtime_version,
                    'evaluation':{'passed':False,'checks':[{'id':'execution','label':'业务 Agent 完整执行结束','passed':False}],'score':0}}
            if search_started:result['execution']=self.agent.execution
            if cancelled:result['cancelled']=True
            await run_blocking(self.repository.finish_turn, chat_id,result,failed=True)
            if cancelled:raise
            raise ServiceError(error.status if isinstance(error,ServiceError) else 502,text) from error
