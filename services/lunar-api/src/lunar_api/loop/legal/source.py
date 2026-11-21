from lunar_api.loop.core.protocol import ServiceError


def bind_source(review, execution, business):
    if not business.get('replayVersion'):
        raise ServiceError(409, '业务服务尚未提供原请求重放，请更新并重启业务服务。')
    if (execution.get('executionKind', 'public') != 'public' or execution.get('kind', 'search') != 'search'
            or execution.get('traceCoverage', 'complete') != 'complete'
            or execution.get('evaluation', {}).get('notApplicable')):
        raise ServiceError(400, '这条记录不是完整的公开搜索；当前闭环只改进检索 skill，不支持问候或生成失败。')
    if (execution.get('model') != business['model'] or execution.get('runtimeVersion') != business['runtimeVersion']
            or execution.get('suiteVersion') != business['suiteVersion']):
        raise ServiceError(409, '原请求的模型、工具或资料版本已变化，请在当前版本重新提问。')
    if execution.get('skillId') != business['currentSkill']['id']:
        raise ServiceError(409, '原请求使用的 skill 已不是当前版本，请在当前版本重新提问后发起改进。')
    task = execution.get('task', {})
    if (not isinstance(task.get('jurisdiction'), str) or not task['jurisdiction'].strip()
            or type(task.get('yearFrom')) is not int or not 0 <= task['yearFrom'] <= 2100
            or task.get('topic') not in ('合同 交付', '合同 付款')):
        raise ServiceError(400, '原请求缺少可重放的地区、年份或主题条件。')
    messages = {m['id']: m['content'] for m in review['messages']}
    turns = review['turns']
    if (len(turns) != 1 or turns[0]['requestId'] != execution['id']
            or messages.get(turns[0]['userMessageId']) != task.get('question')
            or messages.get(turns[0]['assistantMessageId']) != execution.get('text')
            or turns[0]['workflowVersion'] != execution['skillId'] or turns[0]['steps'] != execution.get('trace')):
        raise ServiceError(409, '审核快照与业务请求不一致，不能作为本次改进依据。')
    return {'reviewId': review['id'], 'requestId': execution['id'], 'fingerprint': review['fingerprint'],
            'reviewRevision': review['revision'], 'question': task['question'],
            'conversationId': execution.get('conversationId'), 'execution': execution,
            'humanReview': {k:review['review'][k] for k in ('verdict','issues','evidence','suggestion','expectedBehavior')} if review['review'] else None}


def holdouts_for(task, tasks):
    key = lambda t: (t['jurisdiction'], t['yearFrom'], t['topic'])
    by_id = {t['id']: t for t in tasks}
    pool = [by_id[i] for i in ('nj-payment', 'ca-delivery', 'ma-empty', 'ny-delivery') if i in by_id and key(by_id[i]) != key(task)]
    if len(pool) < 3:
        raise ServiceError(409, '没有三个与原请求条件不同的独立回归场景，不能开始验证。')
    return pool[:3]
