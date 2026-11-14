"""Deterministic intake rules; selection is a review signal, not a diagnosis."""

import hashlib
import os
import re

POLICY_VERSION = 'legal-collection-v1'
CATEGORIES = {
    'problem': '程序异常或检查失败', 'correction': '用户纠错线索 · 待核查',
    'sample': '正常搜索抽样', 'routine': '问候或普通澄清', 'unsampled': '正常搜索未抽中',
    'validation': '固定回归验证', 'manual': '人工导入或采集', 'legacy': '规则上线前的记录',
}
# Restrict to explicit assertions. Shortening, examples and ordinary followups do
# not establish an error. This is a Chinese MVP, not semantic feedback detection.
CORRECTION = re.compile(
    r'(?:地区|地域|年份|时间范围|检索范围|引用|资料来源|检索条件|州名|答案|回答)[^。！？\n]{0,14}(?:错了|不对|有误|错误|不符合|不准确|不一致|无效)'
    r'|(?:你|刚才的回答)[^。！？\n]{0,12}(?:理解错了|搞错了|弄错了|漏掉了|忽略了)'
    r'|(?:我说的是|我要求的是|我限定的是)[^。！？\n]{0,20}(?:州|地区|年份|范围|资料|引用)'
)


def policy():
    try:
        rate = int(os.getenv('RSI_LEGAL_SAMPLE_PERCENT', '10'))
    except ValueError:
        rate = 10
    if not 0 <= rate <= 100:
        rate = 10
    return {'version': POLICY_VERSION, 'normalSamplePercent': rate, 'categories': CATEGORIES,
            'limitation': '规则仅筛选待分析线索，不确认原因或法律准确性，不自动修改 skill。'}


def select(result, validation=False):
    config = policy()
    decision = {'policyVersion': config['version'], 'normalSamplePercent': config['normalSamplePercent'],
                'conversationId': result.get('conversationId'), 'previousRequestId': result.get('previousRequestId'),
                'selected': False, 'priority': 'normal', 'signals': [], 'reasons': []}

    def finish(category, selected, reasons, signals=(), priority='normal'):
        decision.update(category=category, label=CATEGORIES[category], selected=selected,
                        reasons=reasons, signals=list(signals), priority=priority)
        return decision

    if validation or result.get('executionKind') == 'evaluation':
        return finish('validation', False, ['固定回归任务用于验证候选，单独展示，不混入真实用户问题队列。'])

    trace = result.get('trace', [])
    evaluation = result['evaluation']
    failed = [c for c in evaluation['checks'] if c.get('passed') is False]
    reasons, signals = [], []
    if result.get('kind') == 'error' or any(s.get('status') == 'error' for s in trace):
        reasons.append('本轮执行出现错误，需核对失败步骤。'); signals.append('execution_error')
    if result.get('traceCoverage', 'complete') != 'complete':
        reasons.append('执行轨迹不完整，需核查缺失记录。'); signals.append('trace_incomplete')
    if not evaluation.get('notApplicable'):
        reasons.extend('程序检查未通过：' + str(c['label']) for c in failed)
        signals.extend('check:' + str(c['id']) for c in failed)
        if evaluation.get('passed') is False and not failed:
            reasons.append('整体执行检查未通过，需核查检查明细。'); signals.append('evaluation_failed')
    if reasons:
        return finish('problem', True, reasons, signals, 'high')

    question = result['task']['question']
    if result.get('previousRequestId') and CORRECTION.search(question):
        return finish('correction', True, ['用户本轮出现明确纠错措辞；需同时查看上一轮，尚未确认系统确实出错。'], ['explicit_correction'])
    if result.get('kind') == 'reply' or evaluation.get('notApplicable'):
        return finish('routine', False, ['本轮为问候、能力说明或普通澄清，没有执行资料检索。'])

    bucket = int(hashlib.sha256((POLICY_VERSION + ':' + result['id']).encode()).hexdigest()[:8], 16) % 100
    decision['sampleBucket'] = bucket
    if bucket < config['normalSamplePercent']:
        return finish('sample', True, ['程序检查通过，按请求编号稳定抽样，用于发现规则未覆盖的问题。'], ['normal_sample'])
    return finish('unsampled', False, ['程序检查通过，本次未抽中正常搜索样本；完整执行记录仍可追溯。'])


def default_decision(source):
    category = 'legacy' if source['kind'] == 'agent_run' else 'manual'
    return {'policyVersion': 'legacy' if category == 'legacy' else 'manual', 'selected': category == 'manual',
            'category': category, 'label': CATEGORIES[category], 'priority': 'normal', 'signals': [],
            'reasons': ['此记录早于自动筛选，不根据不完整历史推定结果；可在全部记录中查看。'] if category == 'legacy'
                       else ['人工导入或主动采集的快照进入审核队列，不参与自动抽样。']}
