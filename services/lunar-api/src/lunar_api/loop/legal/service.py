import asyncio
from uuid import uuid4
from lunar_api.loop.core.protocol import ServiceError
from lunar_api.loop.evolution.summary import model_identity
from lunar_api.loop.legal.client import LegalClient
from lunar_api.loop.legal.observer import RSIObserver
from lunar_api.loop.legal.collection import select
from lunar_api.loop.legal.source import bind_source, holdouts_for
from lunar_api.loop.review.contracts import validate_record
from lunar_api.loop.storage.store import now
from lunar_api.loop.execution.legal import legal_snapshot

SUITE_VERSION='legal-search-scope-2026-11-10.1'


def gate_pairs(pairs,source=False):
    complete=len(pairs)==4 and all(p.get('before') and p.get('after') for p in pairs)
    checks=[{'label':'四个场景均有实际执行记录','passed':complete},
            {'label':'候选通过全部固定程序检查','passed':complete and all(p['after']['evaluation']['passed'] for p in pairs)},
            {'label':'原有通过项不退步','passed':complete and all(not c['passed'] or next(n['passed'] for n in p['after']['evaluation']['checks'] if n['id']==c['id']) for p in pairs for c in p['before']['evaluation']['checks'])},
            {'label':'至少一个未提供给 RSI 的回归场景改善','passed':complete and any(p['split']=='holdout' and p['after']['evaluation']['score']>p['before']['evaluation']['score'] for p in pairs)}]
    if source:
        checks.append({'label':'所选原请求的程序检查确实改善','passed':complete and pairs[0]['after']['evaluation']['score']>pairs[0]['before']['evaluation']['score']})
    return {'passed':all(c['passed'] for c in checks),'checks':checks,'limitation':'仅验证原问题与合成回归的检索范围、取回和引用编号，不证明法律解释正确。'}


class LegalService:
    def __init__(self,repository,ai,reviews,client=None,executions=None):
        self.repository,self.ai,self.reviews=repository,ai,reviews;self.client=client or LegalClient()
        self.observer=RSIObserver();self.task=None;self.run_id=None;self.lock=asyncio.Lock()
        self.executions=executions
    async def view(self):
        try:business=await self.client.state();business.update(online=True,url=self.client.url)
        except ServiceError as error:business={'online':False,'error':error.message,'url':self.client.url,'tasks':[],'searches':[]}
        return {'business':business,'model':model_identity(self.ai),'configured':self.ai.public().get('configured',False),
                'running':bool(self.task and not self.task.done()),'runId':self.run_id,'suiteVersion':SUITE_VERSION,
                'runs':[{**{k:r.get(k) for k in ('id','createdAt','status','stage','calls','maxCalls','reason')},'sourceRequestId':r.get('source',{}).get('requestId'),'sourceReviewId':r.get('source',{}).get('reviewId')} for r in self.repository.runs()],
                'memories':self.repository.memories()}
    def record(self,result,validation=False):
        try:
            collection=select(result,validation)
            raw={'schemaVersion':1,'source':{'platform':'法律搜索 Agent · 合成资料实跑','recordId':result['id'],'kind':'agent_run'},'title':result['task']['title']+' · '+result['skillId'],'taskType':'法律搜索 skill 实际执行',
                 'messages':[{'id':'user','role':'user','content':result['task']['question']},{'id':'answer','role':'assistant','content':result['text']}],
                 'turns':[{'requestId':result['id'],'userMessageId':'user','assistantMessageId':'answer','coverage':result.get('traceCoverage','complete'),'model':result['model']['model'],'workflowVersion':result['skillId'],'steps':result['trace']}]}
            if 'execution' in result:
                raw['turns'][0]['execution']=result['execution']
            identifier=self.reviews.ingest(validate_record(raw),collection)[0]
            failed=[c['label'] for c in result['evaluation']['checks'] if not c['passed']]
            if failed and collection['selected'] and collection['category']=='problem':
                self.repository.memory({'id':'observed:'+result['id'],'createdAt':result.get('createdAt',now()),'status':'observed','scope':'法律搜索执行监控','skillId':result['skillId'],
                    'lesson':'本次检查发现：'+'；'.join(failed),'evidence':{'requestId':result['id'],'reviewId':identifier,'failedChecks':failed}})
            if self.executions is not None:
                try:self.executions.detail(result['id'],'legal-search')
                except ServiceError as error:
                    if error.status!=404:raise
                    self.executions.ingest(legal_snapshot(result,identifier,now()))
            return identifier
        except (KeyError,TypeError) as error:raise ServiceError(400,'业务执行事件结构不完整。') from error
    async def execute(self,run,task,skill,source_request=None):
        if run['calls']>=run['maxCalls']:raise ServiceError(400,'本轮模型调用预算已用完。')
        run.update(calls=run['calls']+1,stage='业务 Agent 执行 '+task['title']);self.repository.save_run(run)
        result=await self.client.replay(source_request,skill,run['replayVersion']) if source_request else await self.client.execute(task['id'],skill)
        if result['model']!=run['businessModel'] or result['suiteVersion']!=SUITE_VERSION or result['runtimeVersion']!=run['runtimeVersion']:raise ServiceError(409,'业务模型、工具或资料版本在验证期间变化。')
        if source_request and (result.get('replayVersion')!=run['replayVersion'] or result.get('replayOf')!=source_request):raise ServiceError(409,'原问题重放来源或实现版本不一致。')
        if result['calls']==0:run['calls']-=1
        result['reviewId']=self.record(result,validation=True);self.repository.save_run(run);return result
    async def source_for(self,review_id,business):
        review=self.reviews.detail(review_id)
        if review['source']['kind']!='agent_run':raise ServiceError(400,'只能从业务 Agent 的实际请求发起改进，不能执行导入日志或静态示例。')
        if review['collection']['category']=='validation':raise ServiceError(400,'这是内部回归记录，请选择一条用户的公开搜索请求。')
        execution=await self.client.snapshot(review['source']['recordId'])
        return bind_source(review,execution,business)

    async def review_view(self,review_id):
        self.reviews.detail(review_id)
        runs=[{k:r.get(k) for k in ('id','status','createdAt','reason','calls','maxCalls')} for r in self.repository.for_review(review_id)]
        try:
            business=await self.client.state();source=await self.source_for(review_id,business)
            if not self.ai.public().get('configured') or not business.get('configured'):raise ServiceError(503,'请先配置两个服务的模型。')
            return {'eligible':True,'sourceRequestId':source['requestId'],'question':source['question'],'maxCalls':9,'running':bool(self.task and not self.task.done()),'runs':runs,
                    'reason':'重放这条请求，复现问题后提出候选；原问题和三个独立场景通过后发布。'}
        except ServiceError as error:
            return {'eligible':False,'reason':error.message,'runs':runs,'maxCalls':9}

    async def start(self,review_id=None,fingerprint=None,review_revision=None):
        if not self.ai.public().get('configured') or not hasattr(self.ai,'answer_once'):raise ServiceError(503,'RSI 服务尚未配置模型。')
        if self.lock.locked() or self.task and not self.task.done():raise ServiceError(409,'已有改进任务正在执行。')
        business=await self.client.state()
        if not business.get('configured'):raise ServiceError(503,'法律搜索服务尚未配置模型。')
        if business['currentSkill'].get('fallbackReason'):raise ServiceError(409,business['currentSkill']['fallbackReason'])
        if business['suiteVersion']!=SUITE_VERSION or len(business['tasks'])!=4:raise ServiceError(409,'两个服务的场景协议版本不同。')
        source=await self.source_for(review_id,business) if review_id else None
        if source and source['fingerprint']!=fingerprint:raise ServiceError(409,'请基于当前审核快照发起改进。')
        if source and source['reviewRevision']!=review_revision:raise ServiceError(409,'审核意见已更新，请刷新后基于最新审核版本发起改进。')
        tasks=[source['execution']['task'],*holdouts_for(source['execution']['task'],business['tasks'])] if source else business['tasks']
        run={'id':str(uuid4()),'createdAt':now(),'status':'queued','stage':'等待业务服务执行','calls':0,'maxCalls':9,'mode':'live',
             'model':model_identity(self.ai),'businessModel':business['model'],'runtimeVersion':business['runtimeVersion'],'baseSkill':business['currentSkill'],'tasks':tasks,'pairs':[],'suiteVersion':SUITE_VERSION}
        if source:run.update(source=source,replayVersion=business['replayVersion'])
        self.repository.save_run(run,begin=True);self.run_id=run['id'];self.task=asyncio.create_task(self.run(run));return run
    async def run(self,run):
        memory=None
        async with self.lock:
            try:
                run['status']='running';dev=run['tasks'][0]
                source_request=run.get('source',{}).get('requestId')
                before=await self.execute(run,dev,run['baseSkill'],source_request);run['pairs'].append({'id':dev['id'],'split':'development','before':before})
                self.repository.save_run(run)
                if source_request and before['evaluation']['passed']:
                    run.update(status='no_issue',stage='原问题重放完成',reason='本轮固定程序检查未复现失败，保留当前 skill；这不代表答案的法律准确性已验证。',finishedAt=now())
                    self.repository.finish(run,None);return
                verified=[{k:m[k] for k in ('lesson','evidence','skillId')} for m in self.repository.memories() if m['status']=='verified' and m.get('model')==run['businessModel'] and m.get('runtimeVersion')==run['runtimeVersion'] and m.get('suiteVersion')==SUITE_VERSION][:5]
                messages=self.observer.messages(before,run['baseSkill'],verified,run.get('source',{}).get('execution'),run.get('source',{}).get('humanReview'))
                if run['calls']>=run['maxCalls']:raise ServiceError(400,'调用预算不足。')
                run.update(calls=run['calls']+1,stage='RSI Agent 分析执行轨迹并提出候选 skill');self.repository.save_run(run)
                raw=await asyncio.wait_for(self.ai.answer_once(messages),90);run['proposalTrace']={'messages':messages,'raw':raw};self.repository.save_run(run)
                proposal=self.observer.candidate(raw)
                candidate={**proposal,'id':'legal-skill-'+str(uuid4())[:8],'parentId':run['baseSkill']['id'],'model':run['businessModel'],'runtimeVersion':run['runtimeVersion'],'createdAt':now()};run['candidate']=candidate
                memory={'id':str(uuid4()),'createdAt':now(),'runId':run['id'],'status':'candidate','lesson':str(proposal.get('reason',''))[:1200],
                        'scope':'法律搜索地区与时间约束','skillId':candidate['id'],'model':run['businessModel'],'runtimeVersion':run['runtimeVersion'],'suiteVersion':SUITE_VERSION,
                        'evidence':{'requestId':before['id'],'reviewId':before['reviewId'],'sourceRequestId':source_request,'sourceReviewId':run.get('source',{}).get('reviewId'),'failedChecks':[c['label'] for c in before['evaluation']['checks'] if not c['passed']]}}
                self.repository.memory(memory)
                for task in run['tasks'][1:]:
                    result=await self.execute(run,task,run['baseSkill']);run['pairs'].append({'id':task['id'],'split':'holdout','before':result});self.repository.save_run(run)
                for pair in run['pairs']:
                    pair['after']=await self.execute(run,next(t for t in run['tasks'] if t['id']==pair['id']),candidate,source_request if pair['split']=='development' else None);self.repository.save_run(run)
                if run['model']!=model_identity(self.ai):raise ServiceError(409,'RSI 模型配置改变，拒绝发布。')
                gate=gate_pairs(run['pairs'],bool(source_request));run['gate']=gate
                if gate['passed']:
                    run.update(status='publishing',stage='回归通过，将 skill 发布给业务服务');self.repository.save_run(run)
                    payload={'skill':candidate,'expectedHead':{'id':run['baseSkill']['id'],'revision':run['baseSkill']['revision']},'model':run['businessModel'],'runtimeVersion':run['runtimeVersion'],'runId':run['id'],'suiteVersion':SUITE_VERSION,'gatePassed':True}
                    if source_request:payload['replayVersion']=run['replayVersion']
                    try:await self.client.publish(payload)
                    except ServiceError:
                        head=(await self.client.state())['publishedSkill']
                        if head.get('validationRunId')!=run['id'] or head['id']!=candidate['id']:raise
                run.update(status='published' if gate['passed'] else 'rejected',stage='验证完成',finishedAt=now(),reason='业务服务已采用新 skill，后续搜索使用新版本。' if gate['passed'] else '候选未通过门槛，业务服务继续使用原 skill。')
                memory.update(status='verified' if gate['passed'] else 'rejected',verification=gate,holdoutIds=[t['id'] for t in run['tasks'][1:]])
                self.repository.finish(run,memory)
            except asyncio.CancelledError:
                run.update(status='interrupted',reason='任务中断；若处于发布阶段，请核对业务服务当前版本。',finishedAt=now())
                if memory:memory['status']='interrupted'
                self.repository.finish(run,memory);raise
            except Exception as error:
                publishing=run['status']=='publishing'
                run.update(status='publish_unknown' if publishing else 'failed',reason=error.message if isinstance(error,ServiceError) else '执行失败；请检查两个服务的运行记录。',finishedAt=now())
                if memory:memory['status']='unconfirmed' if publishing else 'rejected'
                self.repository.finish(run,memory)
    async def rollback(self,identifier,revision):
        if self.lock.locked():raise ServiceError(409,'请先结束当前执行。')
        await self.client.rollback({'skillId':identifier,'revision':revision})
        for memory in self.repository.memories():
            if memory.get('skillId')==identifier and memory['status']=='verified':memory['status']='rolled_back';self.repository.memory(memory)
        return await self.view()
    async def close(self):
        if self.task and not self.task.done():
            self.task.cancel()
            try:await self.task
            except asyncio.CancelledError:pass
