import copy
import asyncio
import json
from time import monotonic
from legal_search.core.protocol import ServiceError, parse_object
from legal_search.storage.repository import now
from legal_search.search.projection import AnswerProjection


def context_for(chat):
    messages=[{'role':m['role'],'content':m['content']} for m in chat['messages'][:-2] if m.get('status')=='complete']
    selected=[];size=0
    for item in reversed(messages[-12:]):
        if size+len(item['content'])>24000:break
        selected.append(item);size+=len(item['content'])
    return list(reversed(selected))


def plan_messages(message,history):
    instructions='''你是法律资料搜索 Agent 的意图路由器，只决定下一步，不直接回答资料内容。
用户可以自由提问、补充条件或追问。历史仅用于理解指代与表达要求，不是已核验法律依据。
当前工具只覆盖合成的合同交付、合同付款资料；未连接真实法律数据库。
涉及资料内容的检索、解释、总结、改写一律返回 search，包括“把刚才的内容再简短一点”“用表格回答”等追问；此时继承历史用户消息中的地区、年份和主题，后续搜索工具会重新取得依据。绝不能在 reply.content 中复述、改写旧答案、列出资料或引用编号。
search 格式：{"mode":"search","jurisdiction":"用户要求的地区中文名","yearFrom":起始年份整数,"topic":"合同 交付或合同 付款"}。
地区仅从用户明确表达或历史用户消息继承，不能擅自默认某州；纽约州/New York、新泽西州/New Jersey、加州/California 用中文名。未指定年份时 yearFrom=0。
工具目前只支持起始年份下限。用户要求截止年份、时间区间或排除条件而无法准确表达时，应澄清或说明限制，不要擅自改成另一种条件。
只有问候、能力说明、缺少地区需追问、任务不在当前资料范围时才返回 reply：{"mode":"reply","content":"自然简短的中文回复或澄清问题"}。不要凭模型知识输出法律结论。
示例：历史用户要求“纽约州2024年及以后的合同交付资料”，本轮“把刚才的内容再简短一点”，必须返回 {"mode":"search","jurisdiction":"纽约州","yearFrom":2024,"topic":"合同 交付"}，由后续总结器处理简短要求。
只输出 JSON。'''
    return [{'role':'system','content':instructions},
            {'role':'user','content':json.dumps({'history':history,'message':message},ensure_ascii=False)}]


def validate_plan(value):
    if value.get('mode')=='reply' and set(value)=={'mode','content'} and isinstance(value.get('content'),str) and 0<len(value['content'].strip())<=5000:
        if '[DEMO-' in value['content']:raise ServiceError(502,'问题理解步骤未检索资料，不能直接返回资料引用。请重新发送问题。')
        return value
    if value.get('mode')=='search' and set(value)=={'mode','jurisdiction','yearFrom','topic'}:
        if isinstance(value['jurisdiction'],str) and 0<len(value['jurisdiction'].strip())<=80 and type(value['yearFrom']) is int and 0<=value['yearFrom']<=2100 and value['topic'] in ('合同 交付','合同 付款'):return value
    raise ServiceError(502,'模型返回的问题理解结果无效。')


class ChatAgent:
    def __init__(self,agent,repository,provider,identity,suite_version,runtime):
        self.agent,self.repository,self.provider=agent,repository,provider
        self.identity,self.suite_version,self.runtime=identity,suite_version,runtime

    async def execute(self,chat_id,message,request_id,skill,emit=None):
        chat,cached=self.repository.begin_turn(chat_id,message,request_id)
        if cached:return {'conversation':chat,'result':cached,'cached':True}
        history=context_for(chat);messages=plan_messages(message,history);trace=[];calls=0
        previous=next((m.get('requestId') for m in reversed(chat['messages'][:-2]) if m['role']=='assistant' and m.get('status')=='complete'),None)
        task={'id':'chat:'+request_id,'title':message[:32],'question':message,'jurisdiction':'','yearFrom':0,'topic':''};summary_attempt=None
        emitted=False
        understand_attempt=None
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
            await notify('stage',{'text':'正在理解问题与会话上下文…'})
            started=monotonic();calls+=1
            understand_attempt={'id':'understand','kind':'understand_question','name':'理解问题与对话上下文','status':'error','durationMs':None,'input':{'messages':messages},'output':None}
            raw=await call_model(messages,'reply')
            trace.append({'id':'understand','kind':'understand_question','name':'理解问题与对话上下文','status':'success','durationMs':round((monotonic()-started)*1000,2),'input':{'messages':messages},'output':{'raw':raw}})
            plan=validate_plan(parse_object(raw));trace[0]['output']['plan']=plan
            if plan['mode']=='search':
                task.update(jurisdiction=plan['jurisdiction'].strip(),yearFrom=plan['yearFrom'],topic=plan['topic'])
                await notify('stage',{'text':'正在检索资料并读取原文…'})
                async def on_tools(sources,steps):
                    for step in steps:
                        await notify('stage',{'text':step.get('name',step.get('kind','工具执行'))+'已完成','step':{'kind':step.get('kind'),'status':step.get('status'),'durationMs':step.get('durationMs')}})
                    await notify('stage',{'text':f'已取得 {len(sources)} 条资料，正在生成回答…'})
                async def summarize(inputs):
                    nonlocal calls,summary_attempt
                    inputs[1:1]=[{'role':'system','content':'历史对话用于理解指代与表达要求；事实总结只能由本轮 documents 支持，之前的助手回答不是新证据。'},*copy.deepcopy(history)]
                    calls+=1
                    summary_attempt={'id':'summary-attempt','kind':'summary_attempt','name':'总结模型调用或结果校验失败','status':'error','durationMs':None,'input':{'messages':copy.deepcopy(inputs)},'output':None}
                    answer=await call_model(inputs,'summary');summary_attempt['output']={'raw':answer};return answer
                result=await self.agent.execute(task,skill,summarize,on_tools=on_tools if emit is not None else None)
                result.update(kind='search',trace=[*trace,*result['trace']])
            else:
                summary={'conclusion':plan['content'].strip(),'points':[],'limitations':'本轮为对话说明或澄清，未执行资料检索。'}
                result={'task':task,'skillId':skill['id'],'sources':[],'trace':trace,'messages':messages,'raw':raw,'summary':summary,'text':summary['conclusion'],'kind':'reply',
                        'evaluation':{'passed':True,'checks':[],'score':0,'notApplicable':True,'limitation':'本轮没有检索，不应用检索回归评分。'}}
            result.update(id=request_id,conversationId=chat_id,previousRequestId=previous,calls=calls,model=self.identity(),suiteVersion=self.suite_version,runtimeVersion=self.runtime,createdAt=now())
            if emit is not None and not emitted:await notify('delta',{'text':result['text']})
            await notify('stage',{'text':'正在校验结果并保存本轮记录…'})
            completed=self.repository.finish_turn(chat_id,result)
            return {'conversation':completed,'result':result,'cached':False}
        except (Exception,asyncio.CancelledError) as error:
            cancelled=isinstance(error,asyncio.CancelledError)
            text='连接已断开，本轮回复未完成。' if cancelled else error.message if isinstance(error,ServiceError) else '回复暂时失败，请稍后重新发送。'
            if understand_attempt is not None and not any(s.get('kind')=='understand_question' for s in trace):trace.append(understand_attempt)
            if summary_attempt:trace.append(summary_attempt)
            trace.append({'id':'error','kind':'execution_error','name':'本轮执行失败','status':'error','durationMs':None,'input':None,'output':{'error':text}})
            summary={'conclusion':text,'points':[],'limitations':'回复未完成，不作为法律依据。'}
            result={'id':request_id,'conversationId':chat_id,'previousRequestId':previous,'task':task,'skillId':skill['id'],'sources':[],'trace':trace,'traceCoverage':'partial','messages':messages,'raw':None,'summary':summary,'text':text,'kind':'error','calls':calls,
                    'model':self.identity(),'suiteVersion':self.suite_version,'runtimeVersion':self.runtime,'createdAt':now(),'evaluation':{'passed':False,'checks':[{'id':'execution','label':'业务 Agent 完整执行结束','passed':False}],'score':0}}
            self.repository.finish_turn(chat_id,result,failed=True)
            if cancelled:raise
            raise ServiceError(502,text) from error
