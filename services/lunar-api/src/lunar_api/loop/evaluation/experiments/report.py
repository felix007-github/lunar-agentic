"""Descriptive paired statistics with explicit missing-evidence boundaries."""

from lunar_api.loop.evaluation.experiments.checks import comparison
from lunar_api.loop.evaluation.experiments.common import SIDES

LIMITATION = ('仅比较本固定合成集上的确定性检查，不证明完整语义忠实性或模型整体质量；'
              '全部用例是公开固定回归题。日期边界仅识别 ISO 日期，金额边界仅识别 USD/$ 数字金额。'
              '两臂均分、通过率及耗时仅使用同一有效配对；不是统计显著性结论。'
              '调用与 token 消耗覆盖全部已知执行，未知调用见预算上限；缺失 usage 时 token 为 unknown，费用始终 unknown。')


def mean(values):
    return round(sum(values) / len(values), 3) if values else None


def metrics(run, side):
    arms = [pair[side] for pair in run['pairs']]
    paired = [pair[side] for pair in run['pairs'] if pair['comparison']['status'] != 'incomplete']
    evaluated = [arm['evaluation'] for arm in paired]
    executions = [arm['execution'] for arm in arms if arm['execution'] is not None
                  and arm.get('error', {}).get('code') != 'executor-evidence-mismatch']
    unknown = any(arm['reservedCalls'] > 0 and arm.get('error', {}).get('code') != 'executor-preflight-rejected'
                  and (arm['status'] == 'running' or (arm['execution'] is None and arm['status'] in ('failed', 'cancelled', 'interrupted'))
                       or arm.get('error', {}).get('code') == 'executor-evidence-mismatch') for arm in arms)
    result = {'passRate': mean([int(item['passed']) for item in evaluated]),
              'meanScore': mean([item['score'] for item in evaluated]),
              'meanElapsedMs': mean([arm['execution']['metrics']['elapsedMs'] for arm in paired]),
              'modelCalls': None if unknown else sum(item['metrics']['modelCalls'] for item in executions), 'cost': None}
    for key in ('inputTokens', 'outputTokens', 'totalTokens'):
        values = [item['metrics'][key] for item in executions]
        result[key] = sum(values) if executions and not unknown and all(value is not None for value in values) else None
    return result


def summarize(run):
    for pair in run['pairs']:
        pair['comparison'] = comparison(pair)
    comparisons = [pair['comparison'] for pair in run['pairs']]
    counts = {status: sum(item['status'] == status for item in comparisons) for status in ('improved', 'regressed', 'tied', 'incomplete')}
    valid = len(comparisons) - counts['incomplete']
    critical = sum(len(item['criticalRegressions']) for item in comparisons)
    if run['status'] == 'queued':
        conclusion = 'not_started'
    elif valid != len(comparisons) or run['status'] in ('failed', 'cancelled', 'interrupted'):
        conclusion = 'incomplete'
    elif critical or counts['regressed']:
        conclusion = 'regressed'
    elif counts['improved']:
        conclusion = 'improved'
    else:
        conclusion = 'tied'
    return {'totalPairs': len(comparisons), 'validPairs': valid,
            'improved': counts['improved'], 'regressed': counts['regressed'], 'tied': counts['tied'],
            'failedPairs': sum(any(pair[side]['status'] in ('failed', 'cancelled', 'interrupted') for side in SIDES) for pair in run['pairs']),
            'pendingPairs': sum(any(pair[side]['status'] in ('pending', 'running') for side in SIDES) for pair in run['pairs']),
            'criticalRegressions': critical, 'baseline': metrics(run, 'baseline'), 'candidate': metrics(run, 'candidate'),
            'conclusion': conclusion, 'qualityConclusion': 'not_established', 'limitation': LIMITATION}
